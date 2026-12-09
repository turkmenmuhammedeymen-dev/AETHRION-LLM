# AETHRION CONNECT SDK, tool router and events

CONNECT is shared infrastructure, not a model. Models and agents never see credentials and never choose
their own actor identity; trusted application code creates a client for a fixed `(user_id, actor_id)`.

## Components

| Component | Module |
|---|---|
| Connector Registry | `aethrion/connect/registry.py` |
| Connector Manager / execution | `aethrion/connect/service.py` (`ConnectService`) |
| Authentication Manager (OAuth PKCE, refresh) | `aethrion/connect/oauth.py` |
| Secure Token Vault (AES-GCM, per-user AAD) | `aethrion/connect/store.py` |
| Permission Manager (exact per-actor grants) | `ConnectService.grant/revoke/has_permission` |
| Tool Router + SDK | `aethrion/connect/sdk.py` (`ConnectClient`) |
| Event Manager (exactly-once delivery) | `aethrion/connect/events.py` (`EventManager`) |
| Audit Logger | `ConnectStore.record_audit / audit_events` |
| Adapters | `providers/gmail.py`, `google_workspace.py` (Calendar, Drive, Outlook), `imap_smtp.py` |

## Using CONNECT from a model or agent

```python
from aethrion.connect import ConnectClient, build_connect_service

client = ConnectClient(build_connect_service(), user_id="owner", actor_id="document")
for tool in client.tools():          # only providers this actor may use, with grant status
    print(tool.provider, tool.action, tool.resource_scope, tool.granted)
files = client.call("google_drive", "list_files")
```

`call()` derives the only operation/scope pair the allowlist permits for the action, so a model cannot
request a broader scope. The user must still grant that exact scope to that actor in the CONNECT tab.

Default actor capabilities (`ACTOR_PROVIDERS`): `chat` → Calendar; `email_agent` → Gmail, Outlook, IMAP/SMTP;
`document`, `research`, `code` → Drive. Other specialists have no connector access.

## Adding a connector

Register an adapter with `provider_id`, `execute(...)` and an `action_scopes` mapping
(`{"action": ("read|draft|send|modify|delete", "scope:name")}`). Actions without a declared scope are denied.
Built-in providers use the fixed `ACTION_SCOPES` table and cannot be widened by an adapter.

## Events

```python
events = EventManager(store)
events.subscribe("gmail", "new_message", handler)   # handler(user_id, data) — data is untrusted
events.publish(user_id, "gmail", "new_message", message_id, data)  # 'delivered' | 'duplicate'
```

Each `(user, provider, event_type, event_id)` is delivered at most once; a failed delivery is recorded and not
retried automatically.

## CHAT integration

`aethrion.chat_orchestrator.orchestrate(..., connect=ConnectClient(...))`: calendar questions ("takvimimde ne
var", "toplantılarım") are answered by `google_calendar.list_events` through CONNECT with the fixed `chat` actor.
Missing connection or permission is reported to the user, never hidden. The Space chat builds this client for the
logged-in Space user.
