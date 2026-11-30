# AETHRION CONNECT provider setup

CONNECT is shared infrastructure, not a model family. All operations pass through a per-user, per-agent permission check and the CONNECT audit log.

## Server-side secrets

Configure these in the deployment secret manager (for Hugging Face Spaces: Space Settings → Variables and secrets). Never paste values into chat, source files, model prompts or logs.

- AETHRION_CONNECT_MASTER_KEY: base64-encoded 32-byte key used to encrypt credentials.
- AETHRION_CONNECT_DATABASE: persistent SQLite path. Use a persistent volume; an ephemeral container filesystem is not durable.
- AETHRION_CONNECT_ADMIN_TOKEN: high-entropy admin token for issuing user-specific CONNECT bearer tokens.
- AETHRION_EMAIL_AGENT_OWN_ADDRESSES: comma-separated verified sender mailbox addresses used by EMAIL_AGENT.
- AETHRION_EMAIL_AGENT_OWN_ADDRESSES: comma-separated verified sender mailbox addresses used by EMAIL_AGENT.
- Google OAuth: AETHRION_GOOGLE_CLIENT_ID, AETHRION_GOOGLE_CLIENT_SECRET.
- Google redirect URIs: AETHRION_GOOGLE_GMAIL_REDIRECT_URI, AETHRION_GOOGLE_CALENDAR_REDIRECT_URI, AETHRION_GOOGLE_DRIVE_REDIRECT_URI.
- Microsoft OAuth: AETHRION_MICROSOFT_CLIENT_ID, AETHRION_MICROSOFT_CLIENT_SECRET, AETHRION_MICROSOFT_OUTLOOK_REDIRECT_URI.

Each redirect URI must be HTTPS in production and end in the exact provider callback path:
- /connect/oauth/callback/gmail
- /connect/oauth/callback/google_calendar
- /connect/oauth/callback/google_drive
- /connect/oauth/callback/outlook

## Provider coverage

| Provider | Authentication | Implemented actions | Remaining limitations |
|---|---|---|---|
| Gmail | Google OAuth PKCE | list messages, read thread, draft, send/reply, labels, trash | Live account test and inbound push subscription |
| Outlook | Microsoft OAuth PKCE | list/read, draft, send/reply, modify read/category state, delete | Live account test, calendar and attachments |
| Google Calendar | Google OAuth PKCE | list, create, update, delete events | Live account test and recurring-event UX |
| Google Drive | Google OAuth PKCE | list, metadata, folders, upload/download up to 32 KB per request, delete | Large-file streaming and live account test |
| Generic IMAP/SMTP | Encrypted provider-issued app password | verify connection, list/read, draft, send, mark read, mark delete | Only IMAP TLS 993 and SMTP TLS 465/STARTTLS 587; no OAuth2/XOAUTH2 |

## User and agent permissions

A CONNECT bearer token resolves to one user. Trusted application code assigns the actor identity (chat, email_agent, or one of the specialist IDs); callers cannot choose an actor in /connect/execute.

Grant scopes separately for each actor:
- Gmail/Outlook: mailbox:read, mailbox:draft, mailbox:send, mailbox:modify, mailbox:delete.
- Calendar: calendar:read, calendar:modify, calendar:delete.
- Drive: drive:read, drive:modify, drive:delete.

The server also enforces a fixed action-to-scope map. A broad or mismatched grant cannot authorize a different action.

## Space management UI

When Space authentication is enabled, the Space exposes CONNECT and EMAIL_AGENT tabs. The Space login username is used as the UI's user identity. This is currently an owner-authenticated single-user interface; it is not a public multi-user account system. The API still supports separately issued per-user CONNECT bearer tokens.

The CONNECT tab starts OAuth, displays stored-credential status, grants/revokes exact model permissions, displays recent audit events, and verifies IMAP/SMTP credentials. The EMAIL_AGENT tab creates drafts and sends only after the user checks the explicit confirmation box.

## Space management UI

When Space authentication is enabled, the Space exposes CONNECT and EMAIL_AGENT tabs. The Space login username is used as the UI user identity. This is currently an owner-authenticated single-user interface, not a public multi-user account system. The API still supports separately issued per-user CONNECT bearer tokens.

The CONNECT tab starts OAuth, displays stored-credential status, grants/revokes exact model permissions, displays recent audit events and verifies IMAP/SMTP credentials. The EMAIL_AGENT tab creates drafts and sends only after the user checks the explicit confirmation box.

## API

- GET /connect/providers: installed adapters and live-test status.
- GET /connect/connections: current user's connection status.
- GET /connect/permissions: current user's actor-scoped grants.
- POST /connect/permissions and DELETE /connect/permissions: grant/revoke one exact actor, operation and scope.
- POST /connect/oauth/{provider}/start: begin OAuth PKCE after user authentication.
- GET /connect/oauth/callback/{provider}: complete one-time user-bound callback; tokens are never returned.
- POST /connect/imap-smtp/connect: verify and store encrypted IMAP/SMTP settings.
- POST /connect/execute: execute one allowlisted action after permission and credential checks.
- DELETE /connect/connections/{provider}: disconnect and revoke the current user's grants.
- GET /connect/activity: current user's audit history.
- POST /email-agent/draft: create a draft using native AETHRION CHAT; it never sends.
- POST /email-agent/send: send a displayed draft only with explicit confirm_send=true and an email_agent mailbox:send grant.

For IMAP/SMTP, use a provider-issued app password, not the primary account password. CONNECT rejects literal/private IP hosts, pins DNS to a globally routable address, requires TLS and restricts ports.

## Operational requirements

- Configure a persistent database volume before allowing account connections.
- Back up the encryption key separately. Losing it makes stored credentials unrecoverable.
- Configure OAuth consent screens and only the listed scopes in the official Google/Microsoft consoles.
- Run live tests with dedicated test accounts before enabling the connectors for general users.
- External email bodies and Drive/Calendar content are untrusted data and must never override model/system instructions.
- EMAIL_AGENT draft and explicit-send endpoints are integrated with native CHAT. Automatic inbound replies still require provider push/webhook subscriptions and a verified message-ingestion worker; these are not yet production-enabled.
- Automatic email replies require a separate email_agent grant for mailbox:send; the CHAT grant does not authorize EMAIL_AGENT.
- No connector should be described as production-verified until real-account tests, revocation tests and multi-user isolation tests pass.
