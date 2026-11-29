import tempfile
import unittest
from pathlib import Path

from aethrion.connect import (
    ConnectService, ConnectStore, ConnectorPrincipal, ConnectorRegistry,
    ConnectorRequest, Operation,
)
from aethrion.connect.contracts import (
    ConnectorAlreadyProcessing, ConnectorCredentialMissing, ConnectorPermissionDenied, ConnectorError,
)


class FakeAdapter:
    provider_id = "fake-mail"

    def __init__(self):
        self.calls = 0
        self.extra = {}

    def execute(self, *, operation, action, payload, credential, user_id):
        self.calls += 1
        return {"message_id": "fake-123", "owner": user_id, "subject": payload.get("subject"), **self.extra}


class ConnectCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ConnectStore(Path(self.tmp.name) / "connect.sqlite3", b"x" * 32)
        self.registry = ConnectorRegistry()
        self.adapter = FakeAdapter()
        self.registry.register(self.adapter)
        self.service = ConnectService(self.store, self.registry)
        self.alice = ConnectorPrincipal("alice")
        self.bob = ConnectorPrincipal("bob")
        self.request = ConnectorRequest(
            provider="fake-mail", operation=Operation.READ, action="list_messages",
            resource_scope="mailbox:inbox", payload={"subject": "hello"}, idempotency_key="request-1",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_credentials_are_encrypted_and_user_isolated(self):
        self.service.connect_credential(self.alice, "fake-mail", {"access_token": "secret-alice"})
        self.service.connect_credential(self.bob, "fake-mail", {"access_token": "secret-bob"})
        self.assertEqual(self.store.get_credential("alice", "fake-mail")["access_token"], "secret-alice")
        self.assertEqual(self.store.get_credential("bob", "fake-mail")["access_token"], "secret-bob")
        raw = Path(self.tmp.name, "connect.sqlite3").read_bytes()
        self.assertNotIn(b"secret-alice", raw)
        self.assertNotIn(b"secret-bob", raw)

    def test_missing_exact_permission_is_denied(self):
        self.service.connect_credential(self.alice, "fake-mail", {"access_token": "secret"})
        with self.assertRaises(ConnectorPermissionDenied):
            self.service.execute(self.alice, self.request)
        self.assertEqual(self.adapter.calls, 0)

    def test_missing_credentials_is_denied(self):
        self.service.grant(self.alice, "fake-mail", "read", "mailbox:inbox")
        with self.assertRaises(ConnectorCredentialMissing):
            self.service.execute(self.alice, self.request)

    def test_grants_are_isolated_by_user(self):
        self.service.connect_credential(self.alice, "fake-mail", {"access_token": "secret"})
        self.service.grant(self.alice, "fake-mail", "read", "mailbox:inbox")
        with self.assertRaises(ConnectorPermissionDenied):
            self.service.execute(self.bob, self.request)

    def test_exact_scope_and_operation_are_required(self):
        self.service.connect_credential(self.alice, "fake-mail", {"access_token": "secret"})
        self.service.grant(self.alice, "fake-mail", "send", "mailbox:inbox")
        with self.assertRaises(ConnectorPermissionDenied):
            self.service.execute(self.alice, self.request)

    def test_idempotency_replays_completed_result_without_duplicate_provider_call(self):
        self.service.connect_credential(self.alice, "fake-mail", {"access_token": "secret"})
        self.service.grant(self.alice, "fake-mail", "read", "mailbox:inbox")
        first = self.service.execute(self.alice, self.request)
        with self.assertRaises(ConnectorAlreadyProcessing):
            self.service.execute(self.alice, self.request)
        self.assertEqual(first.data["message_id"], "fake-123")
        self.assertEqual(self.adapter.calls, 1)

    def test_adapter_cannot_return_credential_material(self):
        self.service.connect_credential(self.alice, "fake-mail", {"access_token": "secret"})
        self.service.grant(self.alice, "fake-mail", "read", "mailbox:inbox")
        self.adapter.extra = {"access_token": "leak"}
        with self.assertRaises(ConnectorError):
            self.service.execute(self.alice, self.request)

    def test_rate_limits_are_persistent_and_scoped_per_user_and_bucket(self):
        for _ in range(2):
            self.assertTrue(self.service.consume_rate_limit(
                self.alice, "fake-mail", "sender:one", limit=2, window_seconds=3600
            ))
        self.assertFalse(self.service.consume_rate_limit(
            self.alice, "fake-mail", "sender:one", limit=2, window_seconds=3600
        ))
        self.assertTrue(self.service.consume_rate_limit(
            self.alice, "fake-mail", "sender:two", limit=2, window_seconds=3600
        ))
        self.assertTrue(self.service.consume_rate_limit(
            self.bob, "fake-mail", "sender:one", limit=2, window_seconds=3600
        ))

    def test_disconnect_removes_only_selected_users_credential(self):
        self.service.connect_credential(self.alice, "fake-mail", {"access_token": "alice"})
        self.service.connect_credential(self.bob, "fake-mail", {"access_token": "bob"})
        self.service.grant(self.alice, "fake-mail", "read", "mailbox:inbox")
        self.assertTrue(self.service.disconnect(self.alice, "fake-mail"))
        self.assertIsNone(self.store.get_credential("alice", "fake-mail"))
        self.assertFalse(self.store.has_grant("alice", "fake-mail", "read", "mailbox:inbox"))
        self.assertEqual(self.store.get_credential("bob", "fake-mail")["access_token"], "bob")

    def test_invalid_encryption_key_is_rejected(self):
        with self.assertRaises(ValueError):
            ConnectStore(Path(self.tmp.name) / "bad.sqlite3", b"short")


if __name__ == "__main__":
    unittest.main()
