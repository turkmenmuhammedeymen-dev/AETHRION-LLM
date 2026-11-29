import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from mail_fakes import FakeHttp  # noqa: E402

from aethrion.connect import build_manager  # noqa: E402
from aethrion.connect.ui import ConnectUI  # noqa: E402
from aethrion.connect.vault import generate_key  # noqa: E402

TOKEN = "t" * 32
AUTH = {"Authorization": "Bearer " + TOKEN}
ENV = {"AETHRION_GOOGLE_CLIENT_ID": "cid", "AETHRION_GOOGLE_CLIENT_SECRET": "s",
       "AETHRION_CONNECT_REDIRECT_URI": "https://example.org/oauth/callback"}


@pytest.fixture
def ui(tmp_path):
    http = FakeHttp()
    m = build_manager(tmp_path, http=http, key=generate_key(), env=dict(ENV))
    return ConnectUI(m, "alice", TOKEN), m, http


def call(ui, method, path, body=None, headers=AUTH):
    status, h, out = ui.handle(method, path, headers, json.dumps(body).encode() if body is not None else b"")
    return status, h, out


def test_api_requires_token(ui):
    u, _, _ = ui
    assert call(u, "GET", "/api/connectors", headers={})[0] == 401
    assert call(u, "GET", "/api/connectors", headers={"Authorization": "Bearer wrong"})[0] == 401
    assert call(u, "GET", "/api/connectors")[0] == 200


def test_short_admin_token_is_refused(ui):
    _, m, _ = ui
    with pytest.raises(ValueError):
        ConnectUI(m, "alice", "short")


def test_page_has_security_headers_and_no_inline_user_data(ui):
    status, h, body = call(ui[0], "GET", "/", headers={})
    assert status == 200 and h["X-Content-Type-Options"] == "nosniff" and "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert b"innerHTML:" in body and b"textContent" in body        # data rendered via textContent


def test_connect_flow_via_ui(ui):
    u, m, http = ui
    status, _, out = call(u, "POST", "/api/connectors/gmail/connect", {"permissions": ["read", "send"]})
    url = json.loads(out)["url"]
    assert status == 200 and url.startswith("https://accounts.google.com/") and "gmail.send" in url
    state = url.split("state=")[1].split("&")[0]
    http.token_responses = [(200, {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600})]
    status, h, _ = call(u, "GET", f"/oauth/callback?state={state}&code=abc", headers={})
    assert status == 302 and h["Location"] == "/"
    listing = json.loads(call(u, "GET", "/api/connectors")[2])["connectors"]
    assert next(c for c in listing if c["connector"] == "gmail")["connected"] is True
    assert call(u, "GET", f"/oauth/callback?state={state}&code=abc", headers={})[0] == 400   # replay refused


def test_callback_with_error_or_bad_state(ui):
    u = ui[0]
    assert call(u, "GET", "/oauth/callback?error=access_denied", headers={})[0] == 400
    assert call(u, "GET", "/oauth/callback?state=nope&code=x", headers={})[0] == 400


def test_permissions_activity_and_revoke(ui):
    u, m, _ = ui
    call(u, "POST", "/api/permissions", {"principal": "email_agent", "connector": "gmail", "permissions": ["read"]})
    grants = json.loads(call(u, "GET", "/api/permissions")[2])["grants"]
    assert grants == [{"principal": "email_agent", "connector": "gmail", "permission": "read"}]
    call(u, "DELETE", "/api/permissions", {"principal": "email_agent", "connector": "gmail"})
    assert json.loads(call(u, "GET", "/api/permissions")[2])["grants"] == []
    actions = [a["action"] for a in json.loads(call(u, "GET", "/api/activity")[2])["activity"]]
    assert "grant" in actions and "revoke" in actions


def test_bad_input_is_a_400_not_a_crash(ui):
    u = ui[0]
    assert call(u, "POST", "/api/permissions", {"principal": "x"})[0] == 400
    assert call(u, "POST", "/api/connectors/gmail/connect", {"permissions": ["fly"]})[0] == 400
    assert call(u, "POST", "/api/connectors/nope/connect", {"permissions": ["read"]})[0] == 400
    assert call(u, "GET", "/api/unknown")[0] == 404


def test_password_connector_and_disconnect(ui):
    u, m, _ = ui
    assert call(u, "POST", "/api/connectors/imap_smtp/password", {"imap_host": "imap.example.com", "username": "u", "password": "p"})[0] == 200
    assert m.vault.get("alice", "imap_smtp")["password"] == "p"
    assert json.loads(call(u, "POST", "/api/connectors/imap_smtp/disconnect")[2])["removed"] is True
    listing = json.loads(call(u, "GET", "/api/connectors")[2])["connectors"]
    assert not any(c["connected"] for c in listing)
