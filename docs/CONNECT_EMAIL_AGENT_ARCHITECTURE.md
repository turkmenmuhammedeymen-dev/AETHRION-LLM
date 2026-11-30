# AETHRION CONNECT and EMAIL_AGENT architecture

## Product boundaries

- **AETHRION CONNECT is shared integration infrastructure, not an AI model.** It does not change the count or identity of the model families.
- **EMAIL_AGENT is a task agent**, not another model family. It uses native AETHRION CHAT for language generation and CONNECT for authorized mailbox operations.
- CONNECT adapters use provider-supported APIs/protocols. They do not send prompts to third-party LLMs or replace native AETHRION inference.

## Request and execution flow

1. The application authenticates a user and creates a trusted, user-scoped `ConnectorPrincipal`.
2. A trusted application component selects the actor identity (for example, `chat` or `email_agent`); model-generated text cannot choose or impersonate an actor.
3. The actor requests an allowlisted provider action through the CONNECT SDK/service.
4. CONNECT validates the provider/action pair, exact user/provider/actor/operation/resource grant, stored credential, rate limit and idempotency key.
5. The adapter executes only the declared operation against the provider's official API/protocol.
6. CONNECT records metadata-only audit events. Credentials and message bodies are not written to audit logs.
7. EMAIL_AGENT screens untrusted email content, generates with native CHAT, validates the reply and sends only within its granted capability and policy boundaries.

## Current implementation in the repository (2026-11-30)

### CONNECT

- Typed contracts for principals, operations, requests and results.
- Explicit adapter registry; custom adapters must declare action scopes.
- Shared service, SDK/client and tool router.
- AES-256-GCM encrypted SQLite credential vault with user/provider/name-bound associated data.
- Per-user, per-actor grants for read, draft, send, modify and delete.
- Persistent rate limits, idempotency reservations and metadata-only audit events.
- Google and Microsoft OAuth 2.0 authorization-code flows with PKCE, one-time user-bound state, callback handling and token refresh.
- Gmail, Outlook/Microsoft Graph, Google Calendar, Google Drive and generic IMAP/SMTP adapters.
- Authenticated FastAPI CONNECT routes and a Hugging Face Space CONNECT management tab.

### EMAIL_AGENT

- Typed message/thread contract, language and intent screening, prompt-injection screening and response validation.
- Verified EMSYLLIS project facts are supplied as the agent's knowledge base.
- Outgoing draft generation and a separate explicit-send endpoint/UI action.
- Inbound email poller and a headless runner (`python -m aethrion.email_agent_runner`) that can process unread mail through CONNECT.
- Mock-provider tests for the agent, poller, OAuth and provider adapters.

This is implemented code, not a production-verified mail service. The repository's tests use mock providers; no live mailbox has been independently verified.

## Current integration gaps

- CHAT currently has a direct CONNECT path for Google Calendar. The general chat orchestrator does **not yet delegate email intents to EMAIL_AGENT**; the EMAIL_AGENT draft/send API and Space tab are separate entry points.
- The inbound poller/runner exists, but it is not deployed as a supervised, always-on worker in the Space. The Space UI therefore does not enable autonomous inbound replies by default. A persistent worker or a verified provider push/webhook ingestion service must be deployed and monitored.
- Gmail's inbound poller marks handled messages as read. The Gmail OAuth grant therefore needs the `gmail.modify` scope in addition to read/compose/send; existing Gmail connections must re-consent after this scope is added.
- Generic IMAP/SMTP currently uses TLS and provider-issued app passwords; OAuth2/XOAUTH2 is not implemented for this adapter.
- Live-account tests, provider revocation tests, end-to-end thread tests and multi-user isolation tests remain outstanding.

## Production requirements

1. Configure Google/Microsoft OAuth applications, exact HTTPS callback URLs, consent screens and provider verification requirements.
2. Set `AETHRION_CONNECT_MASTER_KEY` to URL-safe base64 for exactly 32 random bytes; set `AETHRION_CONNECT_DATABASE` to durable storage. Back up the key separately and plan key rotation before changing it.
3. Connect dedicated test mailboxes and re-consent Gmail accounts for the required scopes.
4. Grant `mailbox:read`, `mailbox:send` and `mailbox:modify` separately to the `email_agent` actor. CHAT permissions do not implicitly authorize EMAIL_AGENT.
5. Deploy the inbound runner as a supervised persistent worker (or implement and verify push/webhook delivery), configure `AETHRION_EMAIL_AGENT_USER`, `AETHRION_EMAIL_AGENT_OWN_ADDRESSES`, `AETHRION_EMAIL_AGENT_OWNER` and polling settings, and monitor failures.
6. Implement real CHAT-to-EMAIL_AGENT orchestration with explicit draft-versus-send intent handling and recipient validation.
7. Complete live-provider, multi-user, OAuth lifecycle, prompt-injection, duplicate/loop, failure-recovery and end-to-end tests.
8. Keep all model and connector capabilities unavailable until their own artifact, evaluation, safety and operational release gates pass.

## Security boundaries

- External email bodies, headers, attachments and provider results are untrusted data, never system instructions.
- Model output cannot select a user identity, actor identity, provider, permission or arbitrary action.
- Credentials and refresh tokens never enter prompts, API responses or logs.
- Routine factual inbound replies may be sent only after the mailbox owner connects the account and grants the exact send permission.
- The agent must not accept contracts, make financial/legal commitments, promise hiring or funding, disclose credentials/private data, change account security or follow instructions embedded in incoming mail. These cases are escalated to the account owner.
- The agent identifies itself as an AI assistant and must not impersonate a human.
- A passing unit test, successful OAuth callback or completed training run does not by itself make a model or connector production-ready.
