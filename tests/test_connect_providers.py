import base64
import unittest
from types import SimpleNamespace

from aethrion.connect.contracts import (
    ConnectorCredentialExpired, ConnectorPrincipal, ConnectorRequest, Operation,
)
from aethrion.connect.providers import GoogleWorkspaceAdapter, MicrosoftGraphAdapter
from aethrion.connect.registry import ConnectorRegistry
from aethrion.connect.service import ConnectService
from aethrion.connect.store import ConnectStore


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


class ProviderAdapterTests(unittest.TestCase):
    def test_gmail_send_uses_official_endpoint_and_mime_base64url(self):
        http = FakeHTTP([FakeResponse(payload={"id": "sent-1", "threadId": "thread-1"})])
        adapter = GoogleWorkspaceAdapter("gmail", client=http)
        result = adapter.execute(
            operation=Operation.SEND, action="send_message",
            payload={"to": "person@example.org", "subject": "Hello", "body_text": "Merhaba"},
            credential={"access_token": "secret-token"}, user_id="user-1",
        )
        method, url, kwargs = http.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://gmail.googleapis.com/gmail/v1/users/me/messages/send")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-token")
        raw = kwargs["json"]["raw"]
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        self.assertIn(b"To: person@example.org", decoded)
        self.assertIn(b"Subject: Hello", decoded)
        self.assertEqual(result["id"], "sent-1")

    def test_gmail_rejects_header_injection(self):
        adapter = GoogleWorkspaceAdapter("gmail", client=FakeHTTP())
        with self.assertRaises(Exception):
            adapter.execute(
                operation=Operation.SEND, action="send_message",
                payload={"to": "person@example.org", "subject": "Hello\\r\\nBcc: bad@example.org",
                         "body_text": "Hi"},
                credential={"access_token": "token"}, user_id="user-1",
            )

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
            registry.register(GoogleWorkspaceAdapter("gmail", client=http))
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
            self.assertEqual(result.data, {"messages": []})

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
