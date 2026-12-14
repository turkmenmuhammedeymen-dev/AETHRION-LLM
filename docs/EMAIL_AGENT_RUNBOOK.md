# AETHRION Mail Agent: running it (runbook)

The Mail Agent is the 12th member of the AETHRION family (11 native models + this agent). It has no weights of its own: replies come from the native CHAT model, so it cannot be released before CHAT is.

Architecture and CONNECT contracts: `CONNECT_EMAIL_AGENT_ARCHITECTURE.md`. This page covers the automatic
inbox loop (`aethrion/email_poller.py`), its safety screening (`aethrion/email_screening.py`) and the headless
runner (`aethrion/email_agent_runner.py`).

## What happens to each new message

1. `list_messages` (`mailbox:read`) finds unread inbox mail; `get_thread` loads the thread.
2. Skipped (marked read, never answered): our own mail, `no-reply`, `Auto-Submitted`, bulk/list mail,
   empty mail; threads where we already replied after the message.
3. Not answered, owner notified (`AETHRION_EMAIL_AGENT_OWNER`, once per message): attachments or oversized
   body, legal/financial/credential/account requests, instructions aimed at the AI (prompt injection).
4. Otherwise the native CHAT model gets the verified facts, the detected reply language and category, and the
   email inside `<untrusted_email>` markers. The reply is checked (`validate_reply`): no secrets, no internal
   prompt text, no company-registration/funding/production-ready/payment/employment claims, no human claim,
   only verified URLs, no e-mail address except the sender's. A failed check = nothing sent, owner notified.
5. The signature is added by code (AI assistant, founder, EMSYLLIS, website) and the reply is sent in-thread
   (`reply_to_thread`, `mailbox:send`); the message is then marked read (`mailbox:modify`).

Not retried automatically: a failed send (CONNECT refuses the failed idempotency key; owner is notified).
Retried every pass: model unavailable, missing grant, rate limit (message stays unread).
Duplicate replies are prevented by CONNECT idempotency keys, which survive restarts.

## Run

```
export AETHRION_EMAIL_AGENT_USER=<Space login user that connected Gmail>
export AETHRION_EMAIL_AGENT_OWN_ADDRESSES=contact@emsyllis.tech
export AETHRION_EMAIL_AGENT_OWNER=<founder address>
python -m aethrion.email_agent_runner --status   # shows: native CHAT ready/unavailable, missing grants. Sends nothing.
python -m aethrion.email_agent_runner --once     # one pass
python -m aethrion.email_agent_runner            # continuous (AETHRION_EMAIL_AGENT_POLL_SECONDS, default 60)
```

Prerequisites: Gmail connected in the Space CONNECT tab; grants `mailbox:read`, `mailbox:send`,
`mailbox:modify` for actor `email_agent`; native CHAT and SAFE released and installed. Until CHAT is ready the
runner answers nothing (messages stay unread).

## Limitations

- Verified with mock Gmail only; not yet run against a live mailbox.
- Gmail only. Screening is rule based (keywords/regex): it errs toward notifying the owner and can miss novel phrasing.
- Gmail push is not implemented (polling). The thread window is the last 10 messages.
- Notification de-duplication relies on CONNECT idempotency keys (restart-safe).
