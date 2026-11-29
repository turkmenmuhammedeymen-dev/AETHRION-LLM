import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from mail_fakes import FakeHttp  # noqa: E402

from aethrion.connect import ConnectClient, Permission, ToolRequest, build_manager  # noqa: E402
from aethrion.connect.connectors.imap_smtp import ImapSmtpConnector  # noqa: E402
from aethrion.connect.core import InvalidRequest, NotConnected, PermissionDenied, VaultError, redact  # noqa: E402
from aethrion.connect.events import EventManager  # noqa: E402
from aethrion.connect.http import Http  # noqa: E402
from aethrion.connect.vault import TokenVault, generate_key  # noqa: E402

ENV = {"AETHRION_GOOGLE_CLIENT_ID": "cid", "AETHRION_GOOGLE_CLIENT_SECRET": "csecret",
       "AETHRION_CONNECT_REDIRECT_URI": "https://example.org/cb"}
SECRET = "ya29.SUPERSECRETTOKENVALUE123"


def make(tmp_path, http=None, clock=None):
    http = http or FakeHttp()
    m = build_manager(tmp_path, http=http, key=generate_key(), env=dict(ENV))
    if clock:
        m.auth.clock = clock
    return m, http


def connect_gmail(m, user="alice", token=SECRET):
    m.vault.put(user, "gmail", {"provider": "google", "access_token": token, "refresh_token": "1//refresh",
                                "expires_at": 9e12, "scopes": "x"})


# ---------- vault ----------
def test_vault_encrypts_at_rest(tmp_path):
    v = TokenVault(tmp_path / "v.sqlite", key=generate_key())
    v.put("alice", "gmail", {"access_token": SECRET})
    raw = sqlite3.connect(tmp_path / "v.sqlite").execute("SELECT blob FROM vault").fetchone()[0]
    assert SECRET.encode() not in bytes(raw) and b"alice" not in bytes(raw)
    assert v.get("alice", "gmail")["access_token"] == SECRET


def test_vault_requires_key_and_rejects_wrong_key(tmp_path, monkeypatch):
    monkeypatch.delenv("AETHRION_CONNECT_KEY", raising=False)
    with pytest.raises(VaultError):
        TokenVault(tmp_path / "a.sqlite")
    with pytest.raises(VaultError):
        TokenVault(tmp_path / "b.sqlite", key="not-a-key")
    v1 = TokenVault(tmp_path / "c.sqlite", key=generate_key())
    v1.put("alice", "gmail", {"t": 1})
    v2 = TokenVault(tmp_path / "c.sqlite", key=generate_key())
    with pytest.raises(VaultError) as exc:
        v2.get("alice", "gmail")
    assert "t" not in str(exc.value).replace("stored credential could not be decrypted", "")


def test_vault_blob_moved_to_other_user_is_refused(tmp_path):
    v = TokenVault(tmp_path / "v.sqlite", key=generate_key())
    v.put("alice", "gmail", {"access_token": SECRET})
    db = sqlite3.connect(tmp_path / "v.sqlite")
    db.execute("UPDATE vault SET user_id='bob'"); db.commit()
    with pytest.raises(VaultError):
        v.get("bob", "gmail")


# ---------- permissions ----------
def test_default_deny_and_separate_capabilities(tmp_path):
    m, http = make(tmp_path)
    connect_gmail(m)
    c = ConnectClient(m, "alice", "chat")
    assert c.call("gmail", "list_messages").error.startswith("chat lacks 'read'")
    m.permissions.grant("alice", "chat", "gmail", [Permission.READ])
    assert c.call("gmail", "list_messages").ok
    denied = c.call("gmail", "send_message", to="a@b.co", subject="s", body="b")
    assert not denied.ok and "send" in denied.error
    assert not [x for x in http.calls if x["url"].endswith("/messages/send")]
    assert c.available_tools("gmail") == ["list_messages", "get_message", "get_thread"]


def test_revoke_and_disconnect(tmp_path):
    m, _ = make(tmp_path)
    connect_gmail(m)
    m.permissions.grant("alice", "chat", "gmail", [Permission.READ])
    assert m.disconnect("alice", "gmail")
    assert m.permissions.allowed("alice", "chat", "gmail") == set()
    r = ConnectClient(m, "alice", "chat").call("gmail", "list_messages")
    assert not r.ok


# ---------- manager validation, isolation, audit ----------
def test_validation_unknown_tool_args_and_injection(tmp_path):
    m, _ = make(tmp_path)
    connect_gmail(m)
    m.permissions.grant("alice", "p", "gmail", [Permission.READ, Permission.SEND])
    c = ConnectClient(m, "alice", "p")
    assert "unknown tool" in c.call("gmail", "nuke").error
    assert "unexpected arguments" in c.call("gmail", "list_messages", token="x").error
    assert "missing arguments" in c.call("gmail", "get_message").error
    assert "invalid message_id" in c.call("gmail", "get_message", message_id="../../x").error
    bad = c.call("gmail", "send_message", to="a@b.co\nBcc: evil@x.com", subject="s", body="b")
    assert not bad.ok and "invalid address" in bad.error
    bad = c.call("gmail", "send_message", to="a@b.co", subject="hi\r\nBcc: evil@x.com", body="b")
    assert not bad.ok and "invalid subject" in bad.error


def test_multi_user_isolation(tmp_path):
    m, http = make(tmp_path)
    connect_gmail(m, "alice", "ya29.ALICE_TOKEN_VALUE_123")
    m.permissions.grant("alice", "p", "gmail", [Permission.READ])
    m.permissions.grant("bob", "p", "gmail", [Permission.READ])
    r = ConnectClient(m, "bob", "p").call("gmail", "list_messages")      # bob never connected
    assert not r.ok and "not connected" in r.error
    assert http.calls == []
    ConnectClient(m, "alice", "p").call("gmail", "list_messages")
    assert all("ALICE_TOKEN" in c["headers"]["Authorization"] for c in http.calls)
    assert m.status("bob")[0]["connected"] is False


def test_credentials_never_in_audit_or_errors(tmp_path):
    m, http = make(tmp_path)
    connect_gmail(m)
    m.permissions.grant("alice", "p", "gmail", [Permission.READ])
    http.listing = []
    ConnectClient(m, "alice", "p").call("gmail", "get_message", message_id="missing")
    dump = json.dumps(m.audit.recent("alice"))
    assert SECRET not in dump and "refresh" not in dump
    assert redact({"access_token": "x", "ok": "Bearer abcdefghijklmnop"})["access_token"] == "[redacted]"
    assert "abcdefghijklmnop" not in redact("Authorization: Bearer abcdefghijklmnop")


def test_provider_errors_are_mapped(tmp_path):
    m, http = make(tmp_path)
    connect_gmail(m)
    m.permissions.grant("alice", "p", "gmail", [Permission.SEND])
    http.send_status = 503
    r = ConnectClient(m, "alice", "p").call("gmail", "send_message", to="a@b.co", subject="s", body="b")
    assert not r.ok and "temporarily unavailable" in r.error
    assert [e for e in m.audit.recent("alice", errors_only=True) if e["outcome"] == "error"]


def test_registry_rejects_duplicates(tmp_path):
    from aethrion.connect.connectors import GmailConnector
    m, _ = make(tmp_path)
    with pytest.raises(InvalidRequest):
        m.registry.register(GmailConnector())


# ---------- oauth ----------
def test_oauth_flow_state_single_use_and_user_bound(tmp_path):
    m, http = make(tmp_path)
    url = m.begin_connect("alice", "gmail", [Permission.READ, Permission.SEND])
    assert "code_challenge=" in url and "gmail.send" in url and "gmail.readonly" in url
    assert "gmail.modify" not in url                       # least privilege
    state = url.split("state=")[1].split("&")[0]
    http.token_responses = [(200, {"access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600})]
    assert m.complete_connect(state, "code123", "gmail") == ("alice", "gmail")
    assert m.vault.get("alice", "gmail")["refresh_token"] == "RT1"
    assert m.vault.get("bob", "gmail") is None
    with pytest.raises(InvalidRequest):
        m.complete_connect(state, "code123", "gmail")      # replay


def test_oauth_state_expires(tmp_path):
    t = [1000.0]
    m, http = make(tmp_path, clock=lambda: t[0])
    state = m.begin_connect("alice", "gmail", [Permission.READ]).split("state=")[1].split("&")[0]
    t[0] += 601
    with pytest.raises(InvalidRequest):
        m.complete_connect(state, "c", "gmail")


def test_token_refresh_and_revocation(tmp_path):
    t = [1000.0]
    m, http = make(tmp_path, clock=lambda: t[0])
    m.vault.put("alice", "gmail", {"provider": "google", "access_token": "OLD", "refresh_token": "RT",
                                   "expires_at": 1050.0})
    assert m.auth.access_token("alice", "gmail") == "AT"               # refreshed (expiry within skew)
    assert m.vault.get("alice", "gmail")["refresh_token"] == "RT"
    t[0] += 10000
    http.token_responses = [(400, {"error": "invalid_grant"})]
    with pytest.raises(NotConnected):
        m.auth.access_token("alice", "gmail")
    assert m.vault.get("alice", "gmail") is None                       # stale credentials dropped


def test_begin_requires_https_redirect(tmp_path):
    m = build_manager(tmp_path, http=FakeHttp(), key=generate_key(), env={**ENV, "AETHRION_CONNECT_REDIRECT_URI": "http://evil.com/x"})
    with pytest.raises(Exception):
        m.begin_connect("alice", "gmail", [Permission.READ])


# ---------- http allowlist, events ----------
def test_http_blocks_unlisted_hosts_and_plain_http():
    h = Http()
    for url in ("https://evil.example.com/x", "http://gmail.googleapis.com/x", "https://gmail.googleapis.com.evil.com/x"):
        with pytest.raises(Exception):
            h.request("GET", url)


def test_event_dedupe_and_retry_limit(tmp_path):
    e = EventManager(tmp_path / "e.sqlite")
    assert e.claim("u", "gmail", "m1") and not e.claim("u", "gmail", "m1")
    e.finish("u", "gmail", "m1", ok=False)
    assert e.claim("u", "gmail", "m1")
    e.finish("u", "gmail", "m1", ok=True)
    assert not e.claim("u", "gmail", "m1")
    assert e.claim("v", "gmail", "m1")                      # per-user


# ---------- other connectors on mock providers ----------
class FakeImap:
    def __init__(self): self.stored = []
    def login(self, u, p): self.creds = (u, p)
    def select(self, box): pass
    def uid(self, cmd, *a):
        if cmd == "search": return "OK", [b"4 7"]
        if cmd == "fetch":
            return "OK", [(b"1 (BODY[] {99}", b"From: a@x.com\r\nTo: b@y.com\r\nSubject: Hi\r\nMessage-ID: <m@x>\r\n\r\nBody text")]
        self.stored.append(a); return "OK", []
    def logout(self): pass


class FakeSmtp:
    sent = []
    def login(self, u, p): pass
    def send_message(self, msg): FakeSmtp.sent.append(msg)
    def quit(self): pass


def test_imap_smtp_connector(tmp_path):
    m = build_manager(tmp_path, http=FakeHttp(), key=generate_key(), env=dict(ENV),
                      connectors=[ImapSmtpConnector(lambda h, p: FakeImap(), lambda h, p: FakeSmtp())])
    m.connect_password("alice", "imap_smtp", {"imap_host": "imap.example.com", "smtp_host": "smtp.example.com",
                                              "username": "me@example.com", "password": "pw"})
    m.permissions.grant("alice", "p", "imap_smtp", [Permission.READ, Permission.SEND])
    c = ConnectClient(m, "alice", "p")
    assert c.call("imap_smtp", "list_messages").data == ["4", "7"]
    got = c.call("imap_smtp", "get_message", uid="4").data
    assert got["subject"] == "Hi" and "Body text" in got["body"]
    assert c.call("imap_smtp", "send_message", to="a@x.com", subject="Re: Hi", body="ok", in_reply_to="<m@x>").ok
    assert FakeSmtp.sent[-1]["In-Reply-To"] == "<m@x>"
    assert not c.call("imap_smtp", "mark_read", uid="4").ok          # MODIFY not granted


def test_imap_blocks_private_hosts(tmp_path):
    m = build_manager(tmp_path, http=FakeHttp(), key=generate_key(), env=dict(ENV),
                      connectors=[ImapSmtpConnector(lambda h, p: FakeImap(), lambda h, p: FakeSmtp())])
    for host in ("127.0.0.1", "localhost", "10.0.0.5", "169.254.169.254", "intranet.local"):
        m.connect_password("alice", "imap_smtp", {"imap_host": host, "username": "u", "password": "p"})
        m.permissions.grant("alice", "p", "imap_smtp", [Permission.READ])
        r = ConnectClient(m, "alice", "p").call("imap_smtp", "list_messages")
        assert not r.ok and "host not allowed" in r.error, host


def test_outlook_calendar_drive_tools(tmp_path):
    http = FakeHttp()
    seen = []

    def request(method, url, headers=None, json_body=None, form=None, raw=None, content_type=None, text_limit=500):
        seen.append((method, url, json_body, raw))
        if "mailFolders/inbox" in url: return 200, {"value": [{"id": "o1"}]}
        if url.endswith("/events?" + url.split("/events?")[-1]) and method == "GET" and "calendar" in url: return 200, {"items": [{"id": "e1"}]}
        if url.endswith("/files") and method == "POST": return 200, {"id": "f1"}
        if "/files?" in url: return 200, {"files": [{"id": "f1", "name": "n"}]}
        return 200, {"id": "x"}
    http.request = request
    m, _ = make(tmp_path, http=http)
    for cid in ("outlook", "google_calendar", "google_drive"):
        m.vault.put("alice", cid, {"provider": "google", "access_token": "AT", "refresh_token": "", "expires_at": 9e12})
        m.permissions.grant("alice", "p", cid, [Permission.READ, Permission.MODIFY, Permission.SEND, Permission.DRAFT])
    c = ConnectClient(m, "alice", "p")
    assert c.call("outlook", "list_messages", unread_only=True).data == [{"id": "o1"}]
    assert c.call("outlook", "send_message", to="a@b.co", subject="s", body="b").ok
    assert c.call("google_calendar", "list_events", time_min="2026-12-01T00:00:00Z").data == [{"id": "e1"}]
    assert c.call("google_calendar", "create_event", summary="x", start="2026-12-01T10:00:00Z", end="2026-12-01T11:00:00Z").ok
    assert c.call("google_drive", "list_files", name_contains="a'b").data[0]["id"] == "f1"
    assert c.call("google_drive", "create_text_file", name="n.txt", content="hello").ok
    assert not c.call("google_drive", "delete_file", file_id="f1").ok          # DELETE not granted
    assert any(u.startswith("https://graph.microsoft.com/") for _, u, _, _ in seen)
    assert any("uploadType=media" in u and r == b"hello" for _, u, _, r in seen)
