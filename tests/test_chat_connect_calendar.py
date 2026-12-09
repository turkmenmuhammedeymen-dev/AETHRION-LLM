from aethrion.chat_orchestrator import orchestrate
from aethrion.connect.contracts import ConnectorPermissionDenied


class Client:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def call(self, provider, action, payload=None):
        self.calls.append((provider, action))
        if self.error:
            raise self.error
        return self.result


def test_calendar_question_is_answered_through_connect():
    client = Client({"items": [{"summary": "Toplantı", "start": {"dateTime": "2026-12-01T10:00:00+03:00"}}]})
    out = orchestrate("Takvimimde ne var?", set(), lambda c, p: "x", lambda p: "y", connect=client)
    assert client.calls == [("google_calendar", "list_events")] and "Toplantı" in out


def test_calendar_permission_error_is_reported_not_hidden():
    client = Client(error=ConnectorPermissionDenied("izin yok"))
    out = orchestrate("takvimimi göster", set(), lambda c, p: "x", lambda p: "y", connect=client)
    assert "erişemedim" in out and "calendar:read" in out


def test_without_connect_client_calendar_text_follows_normal_routing():
    out = orchestrate("takvimimi göster", {"chat"}, lambda c, p: "x", lambda p: "sohbet")
    assert out.startswith("sohbet")
