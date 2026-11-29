# AETHRION CONNECT

First-party integration infrastructure for AETHRION. **It is not a model and is not counted as one.**
Models and agents reach external apps only through CONNECT; it owns connectors, credentials, permissions,
routing, auditing and the management UI. No third-party integration platform is used.

## Architecture / data flow

```
model or agent ──ConnectClient(user, principal)──▶ ConnectManager.call()
   1 validate  (known connector/tool, exact argument names, types, sizes, ids)
   2 permission (PermissionManager: default deny, per user + model + connector + capability)
   3 credentials (TokenVault, Fernet-encrypted; OAuth tokens refreshed by AuthManager)
   4 execute    (provider adapter, only allow-listed provider hosts over https)
   5 audit      (AuditLogger, secrets redacted, message bodies never logged)
   ◀── ToolResult(ok, data | error)      (data from providers is untrusted input)
```

| Module | Role |
|---|---|
| `connect/registry.py` | `Connector` base class, `ConnectorRegistry` (add a connector without touching models) |
| `connect/manager.py` | the single choke point for every call; connection flows; status |
| `connect/auth.py` | OAuth 2.0 authorization-code + PKCE, single-use expiring `state`, refresh, revocation handling |
| `connect/vault.py` | encrypted credential store (`AETHRION_CONNECT_KEY`), bound to (user, connector) |
| `connect/permissions.py` | read / draft / send / modify / delete grants |
| `connect/events.py` | atomic claim of external event ids (at-most-once handling, bounded retries) |
| `connect/audit.py` | append-only activity log |
| `connect/sdk.py` | `ConnectClient`: what models call |
| `connect/ui.py` | management interface (stdlib HTTP server + JSON API) |
| `connect/connectors/` | Gmail, Outlook (Graph), IMAP/SMTP, Google Calendar, Google Drive |

## Security and permission model

- Credentials and refresh tokens are encrypted at rest; the vault refuses to run without a valid key.
  A stored record carries its user/connector binding and is re-checked on read, so a record moved to
  another user's slot is rejected.
- Credentials exist only inside the connector handler. They are never returned to a model, put in prompts,
  errors or logs (`redact`).
- Permissions are separate: `read`, `draft`, `send`, `modify`, `delete`. A grant for one never implies another.
  Every tool declares exactly one required permission; registration without one is refused.
- Account connection needs an explicit user action (`begin_connect`). The OAuth `state` is single-use,
  expires after 10 minutes and is bound to one user; requested provider scopes are derived from the permissions
  chosen (e.g. `read` alone never asks for send).
- Users are isolated: every vault/permission/audit/event row is keyed by user id.
- Provider content (mail bodies, files) is untrusted data; tools only return it, nothing in it can invoke a tool.
- Outbound HTTP is limited to official provider hosts over https. IMAP/SMTP hosts must be public (no loopback,
  private, link-local or `.local`), TLS only. Header injection (CR/LF) in addresses/subjects is rejected.
- Revocation: `disconnect` deletes stored credentials and all grants for that connector; a provider-side
  `invalid_grant` also deletes the stale credentials.

## SDK

```python
from aethrion.connect import build_manager, ConnectClient, Permission

manager = build_manager()                                   # AETHRION_CONNECT_DIR / _KEY
manager.permissions.grant("owner", "email_agent", "gmail", [Permission.READ, Permission.SEND])
client = ConnectClient(manager, user_id="owner", principal="email_agent")
client.available_tools("gmail")                             # only what this model may call
result = client.call("gmail", "list_messages", query="is:unread", max_results=10)
if result.ok: ...                                           # result.data (untrusted) / result.error
```

Add a connector: subclass `Connector` (id, name, provider, `scopes` per permission, `tools()` returning
`ToolSpec`s with a permission and handler) and `registry.register(...)`. No model code changes.

Tools: Gmail `list_messages get_message get_thread create_draft send_message modify_labels delete_message`;
Outlook `list_messages get_message create_draft send_message reply mark_read delete_message`;
IMAP/SMTP `list_messages get_message send_message mark_read`;
Calendar `list_events create_event delete_event`; Drive `list_files get_file read_text create_text_file delete_file`.

## Model integration examples

- **EMAIL_AGENT** (`aethrion/email_agent`) uses principal `email_agent` and only `get_*`, `list_messages`,
  `send_message`, `modify_labels` on Gmail.
- **CHAT delegating to a specialist**: give the specialist its own principal and grant only what its task needs;
  the specialist builds `ConnectClient(manager, user, "document")` and calls `read_text` on Drive. CHAT itself holds
  no grant, so it cannot call tools directly.

## Environment variables

| Variable | Purpose |
|---|---|
| `AETHRION_CONNECT_KEY` | Fernet key for the vault. Create: `python -c "from aethrion.connect.vault import generate_key as g; print(g())"`. Keep it secret and backed up; losing it makes stored tokens unreadable. |
| `AETHRION_CONNECT_DIR` | folder for the sqlite state (default `connect_data`) |
| `AETHRION_GOOGLE_CLIENT_ID` / `_CLIENT_SECRET` | Google OAuth client (Gmail, Calendar, Drive) |
| `AETHRION_MS_CLIENT_ID` / `_CLIENT_SECRET` | Microsoft identity platform app (Outlook) |
| `AETHRION_CONNECT_REDIRECT_URI` | exact redirect registered with the providers, `https://<host>/oauth/callback` |
| `AETHRION_CONNECT_USER` | the user id the UI manages |
| `AETHRION_CONNECT_ADMIN_TOKEN` | bearer token (>= 24 chars) for the UI API |
| `AETHRION_CONNECT_HOST` / `_PORT` | UI bind address (default `127.0.0.1:8765`) |

## Gmail connection

1. Google Cloud Console: create a project, enable *Gmail API*, configure the OAuth consent screen
   (add the mailbox as a test user while the app is unverified), create an OAuth client of type *Web application*
   with redirect URI `https://<host>/oauth/callback`.
2. Export the variables above, start `python -m aethrion.connect.ui` behind HTTPS, open the page,
   enter the admin token, press **Connect** on Gmail and choose permissions (`read,send,modify` for the mail agent).
3. Sign in with the mailbox and approve. Then `python -m aethrion.email_agent --grant`.

Note: sensitive Gmail scopes require Google's app verification before accounts outside the test-user list can connect.

## Outlook connection

Azure portal -> App registrations -> new registration (account type as needed), redirect URI (Web)
`https://<host>/oauth/callback`, add a client secret, delegated Graph permissions `Mail.Read`, `Mail.ReadWrite`,
`Mail.Send`, `offline_access`. Put the ids in `AETHRION_MS_*` and connect from the UI.

## Tests

`tests/test_connect.py`, `tests/test_connect_ui.py` (mock providers only, no network): vault encryption and key
handling, cross-user isolation, permission enforcement, validation and injection, OAuth state/refresh/revocation,
duplicate-event prevention, error mapping, IMAP/SMTP, Outlook/Calendar/Drive tools, UI authentication.

## Known limitations

- Verified against mock providers only. No live Gmail/Outlook/Google account has been connected in this repository;
  production readiness is **not** claimed until a live connection is tested by the account owner.
- The UI is a single-user admin console (one configured user id). Multi-tenant sign-in is not implemented;
  the data model is multi-user and isolation is tested at the manager level.
- Mail Agent works with Gmail only (message parsing is Gmail-shaped); other mail connectors are available
  to other agents through the SDK.
- Calendar/Drive: Drive `drive.file` scope means delete only affects files this app created; reading arbitrary
  files uses `drive.readonly`.
- Gmail push notifications (Pub/Sub) are not implemented; polling is used.
