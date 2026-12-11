import unittest

from aethrion.connect.contracts import (
    ConnectorCredentialExpired, ConnectorPrincipal, ConnectorRequest, Operation,
)
from aethrion.connect.contracts import ConnectorError
from aethrion.connect.google_workspace import GoogleWorkspaceAdapter, MicrosoftCalendarAdapter, MicrosoftGraphAdapter
from aethrion.connect.oauth import OAuthManager
from aethrion.connect.providers.gmail import GmailAdapter
from aethrion.connect.registry import ConnectorRegistry
from aethrion.connect.service import ConnectService
from aethrion.connect.store import ConnectStore
from aethrion.connect.runtime import build_connect_service


class FakeResponse:
    def __init__(self, status=200, payload=None, content=b"{}"):
        self.status_code = status
        self._payload = payload or {}
        self.content = content

    def json(self):
        return self._payload


class FakeHTTP:
    def __init__(self, responses=None):
        self.responses = list(responses or [FakeResponse()])
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


class OutlookCalendarTests(unittest.TestCase):
    def run_action(self, http, operation, action, payload):
        return MicrosoftCalendarAdapter(client=http).execute(
            operation=operation, action=action, payload=payload,
            credential={"access_token": "tok"}, user_id="u1")

    def test_create_event_maps_to_graph_shape(self):
        http = FakeHTTP([FakeResponse(payload={"id": "e1"})])
        self.run_action(http, Operation.MODIFY, "create_event", {
            "summary": "Toplantı", "description": "Gündem", "location": "Ofis",
            "start": {"dateTime": "2026-12-12T10:00:00", "timeZone": "Europe/Istanbul"},
            "end": {"dateTime": "2026-12-12T11:00:00"}, "attendees": [{"email": "a@b.co"}]})
        method, url, kw = http.calls[0]
        self.assertEqual((method, url), ("POST", "https://graph.microsoft.com/v1.0/me/events"))
        body = kw["json"]
        self.assertEqual(body["subject"], "Toplantı")
        self.assertEqual(body["end"]["timeZone"], "UTC")
        self.assertEqual(body["attendees"][0]["emailAddress"]["address"], "a@b.co")

    def test_create_event_requires_summary_start_end(self):
        with self.assertRaises(ConnectorError):
            self.run_action(FakeHTTP(), Operation.MODIFY, "create_event", {"summary": "x"})

    def test_list_filter_rejects_injection_and_accepts_iso(self):
        with self.assertRaises(ConnectorError):
            self.run_action(FakeHTTP(), Operation.READ, "list_events", {"timeMin": "2026-01-01' or 1 eq 1 or '"})
        http = FakeHTTP([FakeResponse(payload={"value": []})])
        self.run_action(http, Operation.READ, "list_events", {"timeMin": "2026-12-11T00:00:00Z", "limit": 500})
        params = http.calls[0][2]["params"]
        self.assertEqual(params["$top"], 100)
        self.assertIn("end/dateTime ge '2026-12-11T00:00:00Z'", params["$filter"])

    def test_update_delete_and_wrong_operation(self):
        http = FakeHTTP([FakeResponse(payload={}), FakeResponse(status=204, content=b"")])
        self.run_action(http, Operation.MODIFY, "update_event", {"event_id": "AAMk-1_=", "summary": "Yeni"})
        self.assertEqual(http.calls[0][0], "PATCH"); self.assertIn("AAMk-1_%3D", http.calls[0][1])
        self.run_action(http, Operation.DELETE, "delete_event", {"event_id": "e1"})
        self.assertEqual(http.calls[1][0], "DELETE")
        with self.assertRaises(ConnectorError):
            self.run_action(FakeHTTP(), Operation.READ, "delete_event", {"event_id": "e1"})
        with self.assertRaises(ConnectorError):
            self.run_action(FakeHTTP(), Operation.MODIFY, "create_event", {"summary": "x", "start": {"dateTime": "2026-12-12T10:00"}, "end": {"dateTime": "2026-12-12T11:00"}, "colour": "red"})

    def test_scope_allowlist_covers_every_action(self):
        from aethrion.connect.service import ACTION_SCOPES
        for action in ("list_events", "create_event", "update_event", "delete_event"):
            self.assertIn(("outlook_calendar", action), ACTION_SCOPES)



class ProviderAdapterTests(unittest.TestCase):
    def test_google_calendar_create_event_validates_required_fields(self):
        http = FakeHTTP([FakeResponse(payload={"id": "event-1"})])
        adapter = GoogleWorkspaceAdapter("google_calendar", client=http)
        result = adapter.execute(
            operation=Operation.MODIFY, action="create_event",
            payload={
                "summary": "Project review",
                "start": {"dateTime": "2026-12-01T10:00:00+03:00"},
                "end": {"dateTime": "2026-12-01T10:30:00+03:00"},
            },
            credential={"access_token": "token"}, user_id="user-1",
        )
        self.assertEqual(http.calls[0][0], "POST")
        self.assertIn("/calendar/v3/calendars/primary/events", http.calls[0][1])
        self.assertEqual(result["id"], "event-1")

    def test_google_drive_create_folder_uses_drive_file_scope_endpoint(self):
        http = FakeHTTP([FakeResponse(payload={"id": "folder-1"})])
        adapter = GoogleWorkspaceAdapter("google_drive", client=http)
        result = adapter.execute(
            operation=Operation.MODIFY, action="create_folder",
            payload={"name": "AETHRION"}, credential={"access_token": "token"}, user_id="user-1",
        )
        self.assertEqual(http.calls[0][0], "POST")
        self.assertEqual(http.calls[0][1], "https://www.googleapis.com/drive/v3/files")
        self.assertEqual(http.calls[0][2]["json"]["mimeType"], "application/vnd.google-apps.folder")
        self.assertEqual(result["id"], "folder-1")


    def test_google_drive_upload_is_bounded_and_uses_multipart(self):
        import base64
        http = FakeHTTP([FakeResponse(payload={"id": "file-1", "name": "notes.txt"})])
        adapter = GoogleWorkspaceAdapter("google_drive", client=http)
        result = adapter.execute(
            operation=Operation.MODIFY, action="upload_file",
            payload={"name": "notes.txt", "mime_type": "text/plain",
                     "content_base64": base64.b64encode(b"hello").decode("ascii")},
            credential={"access_token": "token"}, user_id="user-1",
        )
        method, url, kwargs = http.calls[0]
        self.assertEqual(method, "POST")
        self.assertIn("uploadType", kwargs["params"])
        self.assertIn(b"hello", kwargs["content"])
        self.assertEqual(result["id"], "file-1")

    def test_google_drive_upload_rejects_oversized_file(self):
        import base64
        adapter = GoogleWorkspaceAdapter("google_drive", client=FakeHTTP())
        with self.assertRaises(Exception):
            adapter.execute(
                operation=Operation.MODIFY, action="upload_file",
                payload={"name": "large.bin", "mime_type": "application/octet-stream",
                         "content_base64": base64.b64encode(b"x" * 32_001).decode("ascii")},
                credential={"access_token": "token"}, user_id="user-1",
            )

    def test_google_adapter_cannot_execute_another_providers_action(self):
        adapter = GoogleWorkspaceAdapter("google_drive", client=FakeHTTP())
        with self.assertRaises(Exception):
            adapter.execute(
                operation=Operation.READ, action="list_messages", payload={},
                credential={"access_token": "token"}, user_id="user-1",
            )

    def test_outlook_send_uses_graph_sendmail_endpoint(self):
        http = FakeHTTP([FakeResponse(status=202, content=b"")])
        adapter = MicrosoftGraphAdapter(client=http)
        result = adapter.execute(
            operation=Operation.SEND, action="send_message",
            payload={"to": "person@example.org", "subject": "Hello", "body_text": "Merhaba"},
            credential={"access_token": "token"}, user_id="user-1",
        )
        method, url, kwargs = http.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://graph.microsoft.com/v1.0/me/sendMail")
        self.assertEqual(kwargs["json"]["message"]["toRecipients"][0]["emailAddress"]["address"],
                         "person@example.org")
        self.assertEqual(result, {})

    def test_builtin_provider_requires_exact_action_resource_scope(self):
        import tempfile
        from pathlib import Path
        from aethrion.connect.contracts import ConnectorPermissionDenied

        with tempfile.TemporaryDirectory() as directory:
            store = ConnectStore(Path(directory) / "connect.sqlite3", b"s" * 32)
            principal = ConnectorPrincipal("alice")
            store.put_credential("alice", "gmail", "oauth", {"access_token": "token"})
            store.grant("alice", "gmail", "read", "mailbox:inbox", "chat")
            http = FakeHTTP([FakeResponse(payload={"messages": []})])
            registry = ConnectorRegistry()
            registry.register(GmailAdapter(store, OAuthManager(store), http_client=http))
            service = ConnectService(store, registry)
            request = ConnectorRequest(
                provider="gmail", operation=Operation.READ, action="list_messages",
                resource_scope="mailbox:inbox", payload={}, idempotency_key="wrong-scope",
            )
            with self.assertRaises(ConnectorPermissionDenied):
                service.execute(principal, request)
            self.assertEqual(http.calls, [])
            store.grant("alice", "gmail", "read", "mailbox:read", "chat")
            result = service.execute(principal, ConnectorRequest(
                provider="gmail", operation=Operation.READ, action="list_messages",
                resource_scope="mailbox:read", payload={}, idempotency_key="right-scope",
            ))
            self.assertEqual(result.data, {"messages": [], "result_size_estimate": 0})


    def test_runtime_registers_all_four_official_provider_adapters(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            store = ConnectStore(Path(directory) / "connect.sqlite3", b"r" * 32)
            service = build_connect_service(store=store, http_client=FakeHTTP())
            self.assertEqual(
                set(service.registry.available()),
                {"gmail", "outlook", "google_calendar", "outlook_calendar", "google_drive", "imap_smtp"},
            )

    def test_provider_401_is_typed_as_expired_credential(self):
        http = FakeHTTP([FakeResponse(status=401)])
        adapter = MicrosoftGraphAdapter(client=http)
        with self.assertRaises(ConnectorCredentialExpired):
            adapter.execute(
                operation=Operation.READ, action="list_messages", payload={},
                credential={"access_token": "expired"}, user_id="user-1",
            )

    def test_service_refreshes_once_after_provider_401(self):
        import tempfile
        from pathlib import Path

        class Adapter:
            provider_id = "gmail"
            def __init__(self):
                self.calls = 0
            def execute(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise ConnectorCredentialExpired("expired")
                return {"ok": True}

        with tempfile.TemporaryDirectory() as directory:
            store = ConnectStore(Path(directory) / "connect.sqlite3", b"k" * 32)
            principal = ConnectorPrincipal("user-1")
            store.put_credential("user-1", "gmail", "oauth", {"access_token": "old"})
            store.grant("user-1", "gmail", "read", "mailbox:read")
            adapter = Adapter()
            registry = ConnectorRegistry()
            registry.register(adapter)
            def refresh(user, provider):
                store.put_credential(user.user_id, provider, "oauth", {"access_token": "new"})
            service = ConnectService(store, registry, credential_refresher=refresh)
            result = service.execute(principal, ConnectorRequest(
                provider="gmail", operation=Operation.READ, action="list_messages",
                resource_scope="mailbox:read", payload={}, idempotency_key="test-401-refresh",
            ))
            self.assertEqual(result.data, {"ok": True})
            self.assertEqual(adapter.calls, 2)


if __name__ == "__main__":
    unittest.main()
