import unittest

from aethrion.connect.contracts import ConnectorError, Operation
from aethrion.connect.imap_smtp import IMAPSMTPAdapter


class FakeIMAP:
    def __init__(self):
        self.calls = []
    def login(self, *args): return "OK", []
    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return "OK", [b"1"]
    def uid(self, *args):
        self.calls.append(("uid", *args))
        if args[0] == "search":
            return "OK", [b"1 2"]
        if args[0] == "fetch":
            return "OK", [(b"1 (RFC822)", b"From: sender@example.org\\r\\nTo: user@example.org\\r\\nSubject: Hi\\r\\n\\r\\nHello")]
        return "OK", [b""]
    def append(self, *args): self.calls.append(("append", *args)); return "OK", []
    def logout(self): self.calls.append(("logout",)); return "BYE", []


class FakeSMTP:
    def __init__(self): self.sent = []
    def noop(self): return 250, b"OK"
    def send_message(self, message): self.sent.append(message)
    def quit(self): return 221, b"Bye"


class IMAPSMTPTests(unittest.TestCase):
    def setUp(self):
        self.adapter = IMAPSMTPAdapter(
            resolver=lambda host, port, type=None: [
                (2, 1, 6, "", ("8.8.8.8", port))
            ]
        )
        self.credential = {
            "username": "user@example.org", "password": "provider-app-password",
            "imap_host": "imap.example.org", "imap_port": 993,
            "smtp_host": "smtp.example.org", "smtp_port": 465,
        }

    def test_private_and_literal_ip_hosts_are_rejected(self):
        with self.assertRaises(ConnectorError):
            self.adapter._host("127.0.0.1", "IMAP")
        blocked = IMAPSMTPAdapter(
            resolver=lambda host, port, type=None: [(2, 1, 6, "", ("10.0.0.2", port))]
        )
        with self.assertRaises(ConnectorError):
            blocked._public_ip("mail.example.org", 993)

    def test_verify_connection_uses_tls_login_without_sending_mail(self):
        imap, smtp = FakeIMAP(), FakeSMTP()
        self.adapter._imap = lambda config: imap
        self.adapter._smtp = lambda config: smtp
        result = self.adapter.execute(
            operation=Operation.READ, action="verify_connection", payload={},
            credential=self.credential, user_id="user-1",
        )
        self.assertTrue(result["connected"])
        self.assertTrue(result["imap_tls"])
        self.assertTrue(result["smtp_tls"])
        self.assertEqual(smtp.sent, [])

    def test_list_messages_has_bounded_uid_search(self):
        imap = FakeIMAP()
        self.adapter._imap = lambda config: imap
        result = self.adapter.execute(
            operation=Operation.READ, action="list_messages",
            payload={"mailbox": "INBOX", "search": "UNSEEN", "limit": 2},
            credential=self.credential, user_id="user-1",
        )
        self.assertEqual(result["messages"], [{"message_id": "1"}, {"message_id": "2"}])

    def test_message_delete_marks_only_selected_uid_without_global_expunge(self):
        imap = FakeIMAP()
        self.adapter._imap = lambda config: imap
        result = self.adapter.execute(
            operation=Operation.DELETE, action="delete_message",
            payload={"message_id": "7"}, credential=self.credential, user_id="user-1",
        )
        self.assertTrue(result["delete_marked"])
        self.assertTrue(result["deleted"])
        expunge_calls = [call for call in imap.calls if call[0] == "uid" and call[1] == "expunge"]
        self.assertEqual(expunge_calls, [("uid", "expunge", "7")])

    def test_smtp_send_uses_validated_message_and_never_returns_password(self):
        smtp = FakeSMTP()
        self.adapter._smtp = lambda config: smtp
        result = self.adapter.execute(
            operation=Operation.SEND, action="send_message",
            payload={"to": "recipient@example.org", "subject": "Hello", "body_text": "Hi"},
            credential=self.credential, user_id="user-1",
        )
        self.assertEqual(result, {"sent": True, "recipient": "recipient@example.org"})
        self.assertEqual(len(smtp.sent), 1)
        self.assertEqual(smtp.sent[0]["To"], "recipient@example.org")
        self.assertNotIn("provider-app-password", str(result))

    def test_invalid_action_and_subject_header_injection_are_rejected(self):
        with self.assertRaises(ConnectorError):
            self.adapter.execute(
                operation=Operation.READ, action="send_message",
                payload={"to": "recipient@example.org", "subject": "x", "body_text": "y"},
                credential=self.credential, user_id="user-1",
            )
        smtp = FakeSMTP()
        self.adapter._smtp = lambda config: smtp
        with self.assertRaises(ConnectorError):
            self.adapter.execute(
                operation=Operation.SEND, action="send_message",
                payload={"to": "recipient@example.org", "subject": "Hi\\r\\nBcc: attacker@example.org",
                         "body_text": "Hi"},
                credential=self.credential, user_id="user-1",
            )
        self.assertEqual(smtp.sent, [])


if __name__ == "__main__":
    unittest.main()
