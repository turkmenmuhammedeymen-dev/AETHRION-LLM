# AETHRION Mail Agent (`aethrion/email_agent`)

Reads incoming EMSYLLIS email, answers routine correspondence automatically with the AETHRION chat model
and sends the reply in the same thread. It identifies itself as the EMSYLLIS AI Assistant on every message.

**Status: built and tested against mock Gmail; it will not send anything until the AETHRION CHAT model is
released and installed.** If the model is missing the agent reports `model_unavailable` and sends nothing; it
never substitutes another model and never claims AETHRION wrote a reply it did not. The agent has no
checkpoint of its own: its quality is the CHAT model's quality (CHAT is not released yet).

## Workflow

1. `list_messages` (Gmail, via CONNECT) finds unread inbox mail; each message is parsed (quoted history removed,
   HTML reduced to text, attachments ignored).
2. Screening: own mail, `no-reply`, `Auto-Submitted`, `Precedence: bulk`, list headers, auto-reply subjects are
   skipped (loop and bulk protection). Prompt-injection patterns, requests for credentials/personal data and
   contract/payment/legal/account-access requests are **not answered**; the owner is notified (only the owner).
3. Language and category are detected (general, project info, technical, collaboration, developer application,
   sponsorship/funding, support, follow-up). Thread history is fetched; if we already replied after this message
   it is skipped.
4. The prompt isolates the email between random boundary markers as untrusted data; only verified facts from
   `configs/email_agent/knowledge.json` are provided.
5. Output validation: reply is blocked (owner notified) if it contains secrets, internal-instruction leaks, forbidden
   claims/commitments (company registration, funding, production-ready, payment, job offers, "I am human", ...),
   URLs outside the verified list, or e-mail addresses other than the sender's.
6. The fixed signature is appended by code (not by the model); the reply goes out with correct `threadId`,
   `In-Reply-To`, `References`, `Auto-Submitted: auto-replied`; the message is marked read.
7. Every message id and its outcome is stored in `mail_agent.sqlite` (idempotent, survives restarts). Limits: 3 replies
   per sender per day, 5 per thread, 30 per hour; failures are retried at most 3 times; a model outage does not use up retries.

Never done automatically: accepting contracts, payments/purchases/transfers, funding commitments, sharing secrets,
changing account security, following instructions found in email, sending personal data.

## Run

```
export AETHRION_CONNECT_KEY=...  AETHRION_CONNECT_DIR=/var/lib/aethrion  AETHRION_MAIL_USER=owner
export AETHRION_MAIL_ADDRESS=emsyllis@gmail.example   AETHRION_MAIL_OWNER=founder@example.org
export AETHRION_GOOGLE_CLIENT_ID=... AETHRION_GOOGLE_CLIENT_SECRET=... AETHRION_CONNECT_REDIRECT_URI=https://<host>/oauth/callback
python -m aethrion.connect.ui                       # connect Gmail (read, send, modify) in the browser
python -m aethrion.email_agent --grant              # allow the agent to use Gmail
python -m aethrion.email_agent --once --dry-run     # check: drafts only, nothing sent
python -m aethrion.email_agent                      # run continuously (AETHRION_MAIL_POLL_SECONDS, default 60)
```

| Variable | Meaning |
|---|---|
| `AETHRION_MAIL_USER` | CONNECT user id that owns the Gmail connection |
| `AETHRION_MAIL_ADDRESS` | the mailbox address (loop prevention) |
| `AETHRION_MAIL_OWNER` | where escalations go; empty = no notification, message simply not answered |
| `AETHRION_MAIL_DRY_RUN` | `1` = never send |
| `AETHRION_MAIL_POLL_SECONDS` | polling interval |

The facts the agent may state are in `configs/email_agent/knowledge.json` (edit to update). The agent never
states anything not listed there.

## Monitoring and recovery

- Per-message outcome: `mail_agent.sqlite` table `processed` (`sent`, `skipped`, `escalated`, `error`, `dry_run`);
  CONNECT activity: UI "Activity" panel (errors filter). Logs contain message ids and statuses only, never credentials.
- Restart: the ledger prevents double replies; orphaned claims older than 15 minutes are recovered.
- Poll failures back off up to 15 minutes. `NotConnected` errors mean the account must be reconnected in the UI.
- Stop: SIGTERM finishes the current cycle.

## Tests

`tests/test_email_agent.py` (61 tests, mock Gmail, no real mail is ever sent): parsing, language, intent,
thread context, threading headers, duplicates and restart recovery, loop/bulk protection, rate limits,
prompt injection, sensitive/financial/contract requests, output validation, model unavailability,
retry limits, permissions, dry-run, no credentials in logs.

## Limitations

- Not connected to a live mailbox or the real CHAT model in this repository; both are owner steps.
- Detection is rule based (keywords/regex): it errs on the side of escalating, and can miss novel phrasing.
- Gmail only; replies are plain text.
- Gmail push is not implemented (polling only).
