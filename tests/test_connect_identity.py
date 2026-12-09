import tempfile
import unittest
from pathlib import Path

from aethrion.connect.identity import ConnectIdentityStore


class ConnectIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ConnectIdentityStore(Path(self.tmp.name) / "identity.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_authenticates_only_its_user(self):
        token_id, token = self.store.issue_token("alice", "browser")
        principal = self.store.authenticate(token)
        self.assertEqual(principal.user_id, "alice")
        self.assertIsNone(self.store.authenticate("aethrion_connect_invalid"))

    def test_token_is_stored_as_hash_not_plaintext(self):
        _, token = self.store.issue_token("alice")
        raw = Path(self.tmp.name, "identity.sqlite3").read_bytes()
        self.assertNotIn(token.encode(), raw)

    def test_revoked_token_stops_authenticating(self):
        token_id, token = self.store.issue_token("alice")
        self.assertTrue(self.store.revoke_token("alice", token_id))
        self.assertIsNone(self.store.authenticate(token))
        self.assertFalse(self.store.revoke_token("alice", token_id))

    def test_user_cannot_revoke_another_users_token(self):
        token_id, token = self.store.issue_token("alice")
        self.assertFalse(self.store.revoke_token("bob", token_id))
        self.assertEqual(self.store.authenticate(token).user_id, "alice")

    def test_token_metadata_never_contains_raw_token_or_hash(self):
        _, token = self.store.issue_token("alice", "desktop")
        rows = self.store.list_tokens("alice")
        self.assertEqual(rows[0]["label"], "desktop")
        self.assertNotIn("token", rows[0])
        self.assertNotIn("token_hash", rows[0])
        self.assertNotIn(token, str(rows))

    def test_api_auth_dependency_builds_principal_from_per_user_token(self):
        import os
        from unittest.mock import patch
        from aethrion.api import _connect_principal
        token_id, token = self.store.issue_token("api-user", "test")
        with patch.dict(os.environ, {"AETHRION_CONNECT_DATABASE": str(Path(self.tmp.name) / "identity.sqlite3")}):
            principal = _connect_principal("Bearer " + token)
            self.assertEqual(principal.user_id, "api-user")
            with self.assertRaises(Exception):
                _connect_principal("Bearer invalid-token")

if __name__ == "__main__":
    unittest.main()
