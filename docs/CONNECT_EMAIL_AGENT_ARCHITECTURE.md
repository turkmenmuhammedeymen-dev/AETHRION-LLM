# AETHRION CONNECT and EMAIL_AGENT architecture

## Product boundaries

- AETHRION CONNECT is shared first-party application-integration infrastructure. It is not a model and does not change the count or identity of the existing model families.
- EMAIL_AGENT is a task agent that uses AETHRION-LLM for language reasoning and CONNECT for authorized mail operations. It is not a replacement LLM or another model family.
- Existing model inference remains native-only. CONNECT adapters call official provider APIs/protocols; they do not route prompts to third-party LLMs.

## Intended request flow

1. The application authenticates a user and creates a trusted `ConnectorPrincipal` from the verified identity.
2. CHAT classifies the user's intent and delegates email-specific work to EMAIL_AGENT.
3. EMAIL_AGENT creates a typed `ConnectorRequest`; incoming email bodies and attachments remain untrusted data.
4. CONNECT validates the registered provider, exact user/provider/operation/resource grant, connected credential and idempotency key.
5. The adapter executes only the allowlisted operation against the official provider API.
6. CONNECT records a metadata-only audit event. Credentials and message bodies are not written to audit logs.
7. EMAIL_AGENT validates the result and drafts or sends only within the granted operation.

## Current implementation in this change

The initial core contains:
- Typed operation and request contracts.
- Explicit adapter registry.
- AES-256-GCM encrypted SQLite credential storage with user/provider/name-bound associated data.
- Per-user exact grants for read, draft, send, modify and delete operations.
- Per-user audit events that record metadata only.
- Persistent idempotency reservations to suppress duplicate provider side effects.

The service deliberately requires a trusted `ConnectorPrincipal`. The current shared `AETHRION_API_TOKEN` authenticates an application client, not an individual user; it must never be converted into a user identity. No public CONNECT endpoints are exposed until a real user identity/session layer is wired into FastAPI.

## Required environment

- `AETHRION_CONNECT_MASTER_KEY`: URL-safe base64 encoding of exactly 32 random bytes. Generate locally with:
  `python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`
- `AETHRION_CONNECT_DATABASE`: optional SQLite path; default `data/connect/connect.sqlite3`.

Store the master key only in the deployment secret manager. Do not commit it, paste it into prompts, or log it. Back it up securely: losing the key makes stored credentials unrecoverable. Key rotation needs a dedicated migration procedure before changing the key.

## Provider rollout

Adapters must use official provider authentication and APIs:
- Gmail, Google Calendar and Google Drive: Google OAuth 2.0 and official Google APIs.
- Outlook: Microsoft identity platform OAuth 2.0 and Microsoft Graph.
- Generic IMAP/SMTP: TLS plus provider-supported OAuth2/XOAUTH2 where available; passwords/app passwords are not silently assumed.

Each adapter must declare supported actions and required OAuth scopes. Read, draft, send, modify and delete must remain distinct grants. OAuth state must be one-time, expiring and bound to the initiating authenticated user. Redirect URI, issuer, audience, PKCE/state and token refresh responses must be validated before credentials are stored.

## EMAIL_AGENT behavior

Routine factual correspondence may be sent automatically only when:
- the account owner explicitly connected the mailbox and granted the exact send capability;
- the recipient, thread and reply relationship are validated;
- the response is grounded in a versioned, owner-maintained project knowledge base;
- prompt-injection and sensitive-data checks pass;
- duplicate/loop/rate-limit controls pass.

The agent must not independently accept contracts, commit funds, promise employment or compensation, disclose credentials/private data, alter account security, or obey instructions embedded in incoming messages. These cases are withheld and surfaced to the authorized account owner. The agent must identify itself as an AI assistant and must not impersonate a human.

## Production blockers

The initial core is not a production connector release. Before live use, the following are still required:
1. A trusted per-user authentication/session system and authorization dependency.
2. OAuth authorization/state/callback/refresh/revocation lifecycle.
3. Provider adapters for Gmail, Outlook, IMAP/SMTP, Calendar and Drive.
4. Provider-specific scope minimization and consent screens.
5. API routes and a CONNECT management UI.
6. EMAIL_AGENT thread parsing, knowledge grounding, reply threading, sending policies and loop protection.
7. Multi-user, OAuth, provider-mock, injection, audit and end-to-end integration tests.
8. Deployment secrets, database persistence/backup, key rotation and operational monitoring.

Until these gates pass, the project must report CONNECT as core implemented / providers unavailable, and EMAIL_AGENT as not yet connected. No real mailbox is read and no real email is sent by these tests.


## EMAIL_AGENT core implementation status

The current EMAIL_AGENT core in `aethrion/email_agent.py` provides:
- A typed email/thread message contract.
- Suppression of self-messages, auto-generated replies, bulk/list mail and no-reply senders.
- Conservative review routing for legal, financial, credential, sensitive-data and attachment cases.
- Prompt construction that clearly delimits incoming email and thread text as untrusted.
- Native AETHRION CHAT inference injection; model unavailability returns an explicit status and never falls back to another LLM.
- Verified EMSYLLIS facts as the only project knowledge supplied to generation.
- Automatic CONNECT-routed replies for routine inbound messages, with exact `gmail/send/mailbox:send` permission and persistent message idempotency.
- CHAT-requested outgoing draft generation without sending.
- Outgoing draft sending only after an explicit user send action.
- Response checks for prohibited commitments, credential-like strings, control characters and oversized output.

This is a policy/orchestration core with mock-provider tests. It is not yet a live mail service: there is no Gmail OAuth flow, Gmail API adapter, mailbox polling/push listener, real thread retrieval, FastAPI endpoint, user-facing CONNECT UI or deployment secret wiring in this change. Do not connect a real mailbox or advertise autonomous email handling as available until those integrations and end-to-end tests are complete.
