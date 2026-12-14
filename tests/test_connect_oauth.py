import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from aethrion.connect import ConnectStore, ConnectorPrincipal
from aethrion.connect.oauth import (
    GOOGLE_TOKEN, OAuthConfigurationError, OAuthExchangeError, OAuthManager, PROVIDERS,
)


class FakeResponse:
    def __init__(self, payload=None, status_code=200):
        self.payload = payload or {}
        self.status_code = status_code

    def json(self):
        return self.payload


class FakeHttpClient:
    def __init__(self, token_payload=None):
        self.token_payload = token_payload or {}
        self.calls = []

    def post(self, url, *, data, timeout):
        self.calls.append((url, dict(data)))
        if url.endswith("/revoke"):
            return FakeResponse({}, 200)
        return FakeResponse(self.token_payload, 200)


class ConnectOAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ConnectStore(Path(self.tmp.name) / "connect.sqlite3", b"o" * 32)
        self.principal = ConnectorPrincipal("alice")
        self.env = {
            "AETHRION_GOOGLE_CLIENT_ID": "google-client",
            "AETHRION_GOOGLE_CLIENT_SECRET": "google-secret",
            "AETHRION_GOOGLE_GMAIL_REDIRECT_URI": "https://aethrion.example/connect/oauth/callback/gmail",
            "AETHRION_GOOGLE_CALENDAR_REDIRECT_URI": "https://aethrion.example/connect/oauth/callback/google_calendar",
            "AETHRION_GOOGLE_DRIVE_REDIRECT_URI": "https://aethrion.example/connect/oauth/callback/google_drive",
            "AETHRION_MICROSOFT_CLIENT_ID": "ms-client",
            "AETHRION_MICROSOFT_CLIENT_SECRET": "ms-secret",
            "AETHRION_MICROSOFT_OUTLOOK_REDIRECT_URI": "https://aethrion.example/connect/oauth/callback/outlook",
            "AETHRION_MICROSOFT_OUTLOOK_CALENDAR_REDIRECT_URI": "https://aethrion.example/connect/oauth/callback/outlook_calendar",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def token_payload(self, provider="gmail"):
        scopes = PROVIDERS[provider].scopes
        return {
            "access_token": "access-secret-value",
            "refresh_token": "refresh-secret-value",
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": " ".join(scopes),
        }

    def start_flow(self, manager, provider="gmail", principal=None):
        principal = principal or self.principal
        started = manager.start(principal, provider)
        query = parse_qs(urlparse(started["authorization_url"]).query)
        return started, query["state"][0], query

    def test_google_oauth_uses_pkce_and_one_time_user_bound_state(self):
        client = FakeHttpClient(self.token_payload())
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        started, state, query = self.start_flow(manager)
        self.assertEqual(query["code_challenge_method"][0], "S256")
        self.assertTrue(query["code_challenge"][0])
        self.assertEqual(query["access_type"][0], "offline")
        self.assertEqual(query["prompt"][0], "consent")
        result = manager.complete(self.principal, "gmail", state=state, code="auth-code")
        self.assertTrue(result["connected"])
        credential = self.store.get_credential("alice", "gmail")
        self.assertEqual(credential["access_token"], "access-secret-value")
        self.assertEqual(credential["refresh_token"], "refresh-secret-value")
        self.assertEqual(client.calls[0][0], GOOGLE_TOKEN)
        self.assertTrue(client.calls[0][1]["code_verifier"])
        self.assertIsNone(self.store.consume_oauth_state(state, "alice", "gmail", self.env["AETHRION_GOOGLE_GMAIL_REDIRECT_URI"]))


    def test_google_connectors_use_distinct_registered_callback_uris(self):
        manager = OAuthManager(self.store, environ=self.env)
        _, _, gmail_query = self.start_flow(manager, "gmail")
        _, _, calendar_query = self.start_flow(manager, "google_calendar")
        _, _, drive_query = self.start_flow(manager, "google_drive")
        self.assertEqual(gmail_query["redirect_uri"][0], self.env["AETHRION_GOOGLE_GMAIL_REDIRECT_URI"])
        self.assertEqual(calendar_query["redirect_uri"][0], self.env["AETHRION_GOOGLE_CALENDAR_REDIRECT_URI"])
        self.assertEqual(drive_query["redirect_uri"][0], self.env["AETHRION_GOOGLE_DRIVE_REDIRECT_URI"])


    def test_outlook_calendar_uses_its_own_callback_and_calendar_scope(self):
        manager = OAuthManager(self.store, environ=self.env)
        _, _, query = self.start_flow(manager, "outlook_calendar")
        self.assertEqual(query["redirect_uri"][0], self.env["AETHRION_MICROSOFT_OUTLOOK_CALENDAR_REDIRECT_URI"])
        self.assertIn("Calendars.ReadWrite", query["scope"][0])
        self.assertNotIn("Mail", query["scope"][0])

    def test_public_browser_callback_completes_for_state_bound_user(self):
        client = FakeHttpClient(self.token_payload())
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, _ = self.start_flow(manager, "gmail")
        result = manager.complete_callback("gmail", state=state, code="browser-code")
        self.assertTrue(result["connected"])
        self.assertEqual(self.store.get_credential("alice", "gmail")["access_token"], "access-secret-value")
        with self.assertRaises(OAuthExchangeError):
            manager.complete_callback("gmail", state=state, code="replayed-code")

    def test_state_cannot_be_used_by_another_user(self):
        client = FakeHttpClient(self.token_payload())
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, _ = self.start_flow(manager)
        with self.assertRaises(OAuthExchangeError):
            manager.complete(ConnectorPrincipal("bob"), "gmail", state=state, code="code")
        self.assertEqual(client.calls, [])

    def test_missing_configuration_fails_before_state_creation(self):
        manager = OAuthManager(self.store, environ={})
        with self.assertRaises(OAuthConfigurationError):
            manager.start(self.principal, "gmail")

    def test_redirect_uri_rejects_lookalike_localhost_host(self):
        env = dict(self.env)
        env["AETHRION_GOOGLE_GMAIL_REDIRECT_URI"] = "http://localhost.attacker.example/callback"
        manager = OAuthManager(self.store, environ=env)
        with self.assertRaises(OAuthConfigurationError):
            manager.start(self.principal, "gmail")

    def test_unrequested_provider_is_rejected(self):
        manager = OAuthManager(self.store, environ=self.env)
        with self.assertRaises(OAuthConfigurationError):
            manager.start(self.principal, "imap_smtp")

    def test_gmail_oauth_requests_modify_scope_for_poller_mark_read(self):
        self.assertIn(
            "https://www.googleapis.com/auth/gmail.modify",
            PROVIDERS["gmail"].scopes,
        )

    def test_scope_reduction_is_rejected(self):
        payload = self.token_payload()
        payload["scope"] = "https://www.googleapis.com/auth/gmail.readonly"
        client = FakeHttpClient(payload)
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, _ = self.start_flow(manager)
        with self.assertRaises(OAuthExchangeError):
            manager.complete(self.principal, "gmail", state=state, code="code")
        self.assertIsNone(self.store.get_credential("alice", "gmail"))

    def test_outlook_offline_access_is_not_required_in_returned_scope_string(self):
        payload = self.token_payload("outlook")
        payload["scope"] = " ".join(scope for scope in PROVIDERS["outlook"].scopes if scope != "offline_access")
        client = FakeHttpClient(payload)
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, query = self.start_flow(manager, "outlook")
        self.assertIn("offline_access", query["scope"][0])
        result = manager.complete(self.principal, "outlook", state=state, code="code")
        self.assertTrue(result["connected"])


    def test_browser_callback_consumes_state_once_and_keeps_user_binding(self):
        client = FakeHttpClient(self.token_payload())
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, _ = self.start_flow(manager)
        result = manager.complete_callback("gmail", state=state, code="callback-code")
        self.assertTrue(result["connected"])
        self.assertNotIn("user_id", result)
        self.assertIsNotNone(self.store.get_credential("alice", "gmail"))
        with self.assertRaises(OAuthExchangeError):
            manager.complete_callback("gmail", state=state, code="replay-code")
        self.assertEqual(len(client.calls), 1)

    def test_browser_callback_cannot_be_replayed_for_another_provider(self):
        client = FakeHttpClient(self.token_payload())
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, _ = self.start_flow(manager, "gmail")
        with self.assertRaises(OAuthExchangeError):
            manager.complete_callback("outlook", state=state, code="code")
        self.assertEqual(client.calls, [])

    def test_refresh_preserves_refresh_token_when_provider_omits_rotation(self):
        client = FakeHttpClient(self.token_payload())
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, _ = self.start_flow(manager)
        manager.complete(self.principal, "gmail", state=state, code="code")
        client.token_payload = {
            "access_token": "new-access-token", "token_type": "Bearer", "expires_in": 1800,
        }
        result = manager.refresh(self.principal, "gmail")
        self.assertTrue(result["refreshed"])
        credential = self.store.get_credential("alice", "gmail")
        self.assertEqual(credential["access_token"], "new-access-token")
        self.assertEqual(credential["refresh_token"], "refresh-secret-value")

    def test_disconnect_revokes_google_and_removes_grants(self):
        client = FakeHttpClient(self.token_payload())
        manager = OAuthManager(self.store, environ=self.env, http_client=client)
        _, state, _ = self.start_flow(manager)
        manager.complete(self.principal, "gmail", state=state, code="code")
        self.store.grant("alice", "gmail", "send", "mailbox:send")
        result = manager.disconnect(self.principal, "gmail")
        self.assertTrue(result["disconnected"])
        self.assertTrue(result["provider_consent_revoked"])
        self.assertIsNone(self.store.get_credential("alice", "gmail"))
        self.assertFalse(self.store.has_grant("alice", "gmail", "send", "mailbox:send"))


if __name__ == "__main__":
    unittest.main()
