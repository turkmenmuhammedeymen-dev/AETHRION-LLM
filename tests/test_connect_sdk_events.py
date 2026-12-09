import pytest

from aethrion.connect import ConnectService, ConnectStore, ConnectorPrincipal, ConnectorRegistry, Operation
from aethrion.connect.contracts import ConnectorPermissionDenied, ConnectorRequest
from aethrion.connect.events import EventManager
from aethrion.connect.sdk import ConnectClient


class Adapter:
    def __init__(self, provider_id, scopes=None):
        self.provider_id = provider_id
        if scopes is not None:
            self.action_scopes = scopes
        self.calls = []

    def execute(self, *, operation, action, payload, credential, user_id):
        self.calls.append((action, user_id))
        return {"ok": True, "action": action}


@pytest.fixture()
def env(tmp_path):
    store = ConnectStore(tmp_path / "c.sqlite3", b"k" * 32)
    registry = ConnectorRegistry()
    cal = Adapter("google_calendar"); registry.register(cal)
    custom = Adapter("custom_crm"); registry.register(custom)
    return store, registry, ConnectService(store, registry), cal, custom


def test_router_derives_scope_and_enforces_grant(env):
    store, _, service, cal, _ = env
    client = ConnectClient(service, "alice", "chat")
    with pytest.raises(ConnectorPermissionDenied):
        client.call("google_calendar", "list_events")
    principal = ConnectorPrincipal("alice", "chat")
    service.grant(principal, "google_calendar", "read", "calendar:read")
    store.put_credential("alice", "google_calendar", "oauth", {"access_token": "t"})
    assert client.call("google_calendar", "list_events") == {"ok": True, "action": "list_events"}
    assert [t.action for t in client.tools() if t.granted] == ["list_events"]
    # Bob cannot use Alice's grant or credential.
    with pytest.raises(ConnectorPermissionDenied):
        ConnectClient(service, "bob", "chat").call("google_calendar", "list_events")
    assert cal.calls == [("list_events", "alice")]


def test_actor_cannot_reach_providers_outside_its_capabilities(env):
    _, _, service, _, _ = env
    with pytest.raises(ConnectorPermissionDenied):
        ConnectClient(service, "alice", "vision").call("google_calendar", "list_events")
    with pytest.raises(ConnectorPermissionDenied):
        ConnectClient(service, "alice", "chat").call("google_calendar", "drop_everything")


def test_custom_adapter_without_declared_scopes_is_denied(env):
    store, _, service, _, custom = env
    principal = ConnectorPrincipal("alice", "chat")
    service.grant(principal, "custom_crm", "delete", "crm:all")
    store.put_credential("alice", "custom_crm", "oauth", {"access_token": "t"})
    request = ConnectorRequest("custom_crm", Operation.DELETE, "wipe", "crm:all", {}, "k1")
    with pytest.raises(ConnectorPermissionDenied):
        service.execute(principal, request)
    custom.action_scopes = {"wipe": ("delete", "crm:all")}
    assert service.execute(principal, request).data["ok"] is True


def test_events_are_delivered_once_and_failures_are_not_silently_retried(env):
    store, _, _, _, _ = env
    events = EventManager(store)
    seen = []
    assert events.publish("alice", "gmail", "new_message", "m1", {}) == "no_subscribers"
    events.subscribe("gmail", "new_message", lambda user, data: seen.append((user, data["id"])))
    assert events.publish("alice", "gmail", "new_message", "m1", {"id": "m1"}) == "delivered"
    assert events.publish("alice", "gmail", "new_message", "m1", {"id": "m1"}) == "duplicate"
    assert events.publish("bob", "gmail", "new_message", "m1", {"id": "m1"}) == "delivered"
    assert seen == [("alice", "m1"), ("bob", "m1")]
    events.subscribe("gmail", "boom", lambda u, d: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        events.publish("alice", "gmail", "boom", "e1", {})
    assert events.publish("alice", "gmail", "boom", "e1", {}) == "duplicate"
