import base64
from email import message_from_bytes
import unittest

from aethrion.connect.contracts import ConnectorError, Operation
from aethrion.connect.providers.gmail import GmailAdapter


class FakeResponse:
    def __init__(self, payload=None, status_code=200):
        self.payload = payload or {}
        self.status_code = status_code

    def json(self):
        return self.payload


class FakeStore:
    def __init__(self):
        self.credential = {
            "access_token": "access-1",
            "refresh_token": "refresh-1",
            "expires_at": 4_000_000_000,
        }

    def get_credential(self, user_id, provider, name="oauth"):
        return dict(self.credential) if user_id == "alice" and provider == "gmail" else None


class FakeOAuth:
    def __init__(self, store):
        self.store = store
        self.refresh_count = 0

    def refresh(self, principal, provider):
        self.refresh_count += 1
        self.store.credential["access_token"] = "access-2"
        self.store.credential["expires_at"] = 4_000_000_000
        return {"refreshed": True}


class FakeHttpClient:
    def __init__(self):
        self.calls = []
        self.responses = []

    def request(self, method, url, *, headers, params=None, json=None, timeout=20):
        self.calls.append({
            "method": method, "url": url, "headers": dict(headers),
            "params": params, "json": json,
        })
        if self.responses:
            return self.responses.pop(0)
        if method == "GET" and "/threads/" in url:
            return FakeResponse({
                "id": "thread-1",
                "messages": [{
                    "id": "gmail-msg-1",
                    "threadId": "thread-1",
                    "payload": {
                        "mimeType": "text/plain",
                        "headers": [
                            {"name": "From", "value": "Sender <sender@example.org>"},
                            {"name": "To", "value": "contact@emsyllis.tech"},
                            {"name": "Subject", "value": "Question"},
                            {"name": "Message-ID", "value": "<original@example.org>"},
                            {"name": "References", "value": "<prior@example.org>"},
                        ],
                        "body": {"data": base64.urlsafe_b64encode(b"Hello EMSYLLIS").decode().rstrip("=")},
                    },
                }],
            })
        if method == "POST" and url.endswith("/messages/send"):
            return FakeResponse({"id": "sent-1", "threadId": "thread-1"})
        if method == "POST" and url.endswith("/drafts"):
            return FakeResponse({"id": "draft-1", "message": {"id": "draft-message-1"}})
        if method == "POST" and url.endswith("/trash"):
            return FakeResponse({"id": "gmail-msg-1"})
        if method == "GET" and url.endswith("/messages"):
            return FakeResponse({
                "messages": [{"id": "gmail-msg-1", "threadId": "thread-1"}],
                "resultSizeEstimate": 1,
            })
        if method == "POST" and url.endswith("/modify"):
            return FakeResponse({"id": "gmail-msg-1", "labelIds": ["STARRED"]})
        return FakeResponse({})


class GmailAdapterTests(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore()
        self.oauth = FakeOAuth(self.store)
        self.http = FakeHttpClient()
        self.adapter = GmailAdapter(self.store, self.oauth, http_client=self.http)

    def test_list_messages_uses_bounded_query_and_returns_metadata(self):
        result = self.adapter.execute(
            operation=Operation.READ, action="list_messages",
            payload={"query": "is:unread", "max_results": 10},
            credential=self.store.credential, user_id="alice",
        )
        self.assertEqual(result["messages"][0]["message_id"], "gmail-msg-1")
        self.assertEqual(self.http.calls[0]["params"]["maxResults"], 10)

    def test_get_thread_extracts_plain_text_and_headers(self):
        result = self.adapter.execute(
            operation=Operation.READ, action="get_thread",
            payload={"thread_id": "thread-1"},
            credential=self.store.credential, user_id="alice",
        )
        message = result["messages"][0]
        self.assertEqual(message["body_text"], "Hello EMSYLLIS")
        self.assertEqual(message["rfc_message_id"], "<original@example.org>")
        self.assertEqual(message["thread_id"], "thread-1")

    def test_reply_to_thread_preserves_gmail_thread_and_mime_headers(self):
        result = self.adapter.execute(
            operation=Operation.SEND, action="reply_to_thread",
            payload={
                "to": "Sender <sender@example.org>", "subject": "Re: Question",
                "body_text": "Thank you for contacting us.",
                "thread_id": "thread-1", "in_reply_to": "gmail-msg-1",
            },
            credential=self.store.credential, user_id="alice",
        )
        self.assertEqual(result["thread_id"], "thread-1")
        send_call = self.http.calls[-1]
        self.assertEqual(send_call["json"]["threadId"], "thread-1")
        raw = send_call["json"]["raw"]
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        message = message_from_bytes(decoded)
        self.assertEqual(message["In-Reply-To"], "<original@example.org>")
        self.assertEqual(message["References"], "<prior@example.org> <original@example.org>")
        self.assertEqual(message["To"], "sender@example.org")

    def test_oversized_gmail_body_is_marked_truncated_without_decoding(self):
        encoded = "A" * 40_001
        body_text, has_attachments, truncated = self.adapter._decode_body({
            "mimeType": "text/plain", "body": {"data": encoded}
        })
        self.assertEqual(body_text, "")
        self.assertFalse(has_attachments)
        self.assertTrue(truncated)

    def test_reply_target_must_belong_to_thread(self):
        with self.assertRaises(ConnectorError):
            self.adapter.execute(
                operation=Operation.SEND, action="reply_to_thread",
                payload={
                    "to": "sender@example.org", "subject": "Re: Question",
                    "body_text": "Hello", "thread_id": "thread-1", "in_reply_to": "other-message",
                },
                credential=self.store.credential, user_id="alice",
            )

    def test_operation_mismatch_is_rejected(self):
        with self.assertRaises(ConnectorError):
            self.adapter.execute(
                operation=Operation.READ, action="send_message",
                payload={"to": "sender@example.org", "subject": "Hello", "body_text": "Hi"},
                credential=self.store.credential, user_id="alice",
            )

    def test_header_injection_is_rejected(self):
        with self.assertRaises(ConnectorError):
            self.adapter.execute(
                operation=Operation.SEND, action="send_message",
                payload={"to": "sender@example.org\r\nBcc: attacker@example.org",
                         "subject": "Hello", "body_text": "Hi"},
                credential=self.store.credential, user_id="alice",
            )

    def test_unauthorized_api_response_refreshes_once(self):
        self.http.responses = [FakeResponse({}, 401), FakeResponse({
            "messages": [{"id": "gmail-msg-1", "threadId": "thread-1"}],
            "resultSizeEstimate": 1,
        }, 200)]
        self.adapter.execute(
            operation=Operation.READ, action="list_messages",
            payload={"query": "", "max_results": 1},
            credential=self.store.credential, user_id="alice",
        )
        self.assertEqual(self.oauth.refresh_count, 1)
        self.assertEqual(self.http.calls[0]["headers"]["Authorization"], "Bearer access-1")
        self.assertEqual(self.http.calls[1]["headers"]["Authorization"], "Bearer access-2")

    def test_unknown_user_has_no_credential(self):
        with self.assertRaises(ConnectorError):
            self.adapter.execute(
                operation=Operation.READ, action="list_messages",
                payload={"query": "", "max_results": 1},
                credential={}, user_id="bob",
            )


if __name__ == "__main__":
    unittest.main()
