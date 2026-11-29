"""AETHRION Mail Agent: poll -> screen -> understand -> answer with AETHRION chat -> validate -> send.

All mailbox access goes through CONNECT (``ConnectClient``): permissions, credentials and audit
are CONNECT's job. The agent never sees a token.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from email.utils import parseaddr
from typing import Callable

from aethrion.connect.sdk import ConnectClient
from aethrion.email_agent.engine import Engine, ModelUnavailable
from aethrion.email_agent.intent import classify_intent
from aethrion.email_agent.knowledge import Knowledge, load_knowledge
from aethrion.email_agent.language import detect_language
from aethrion.email_agent.models import Email, Verdict
from aethrion.email_agent.parser import parse_message
from aethrion.email_agent.safety import screen_incoming, validate_output
from aethrion.email_agent.store import MailStore

log = logging.getLogger("aethrion.email_agent")
PRINCIPAL = "email_agent"
CONNECTOR = "gmail"
DAY, HOUR = 86400.0, 3600.0


@dataclass
class AgentConfig:
    own_address: str
    owner_address: str = ""
    query: str = "in:inbox is:unread -category:promotions -category:social newer_than:7d"
    max_per_poll: int = 20
    per_sender_per_day: int = 3
    per_thread_total: int = 5
    global_per_hour: int = 30
    dry_run: bool = False

    @classmethod
    def from_env(cls, env=os.environ) -> "AgentConfig":
        own = env.get("AETHRION_MAIL_ADDRESS", "").strip().lower()
        if not own:
            raise RuntimeError("AETHRION_MAIL_ADDRESS is required (the mailbox the agent answers for)")
        return cls(own, env.get("AETHRION_MAIL_OWNER", "").strip().lower(),
                   dry_run=env.get("AETHRION_MAIL_DRY_RUN", "0") == "1")


class MailAgent:
    def __init__(self, client: ConnectClient, engine: Engine, store: MailStore, config: AgentConfig,
                 knowledge: Knowledge | None = None, clock: Callable[[], float] = time.time):
        self.client, self.engine, self.store, self.cfg = client, engine, store, config
        self.knowledge = knowledge or load_knowledge()
        self.clock = clock
        self._own = frozenset({config.own_address})

    # ---- one message ----
    def process(self, email: Email) -> Verdict:
        mid = email.message_id
        screening = screen_incoming(email, self._own)
        if screening.action == "skip":
            if self.store.begin(mid, email.thread_id, email.sender_address):
                self.store.finish(mid, "skipped", screening.reason)
                self._mark_read(mid)
            return Verdict(mid, "skipped", screening.reason)
        if not self.store.begin(mid, email.thread_id, email.sender_address):
            return Verdict(mid, "duplicate", "already_processed")
        try:
            return self._handle(email, screening)
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the loop
            self.store.finish(mid, "error", type(exc).__name__)
            log.error("message %s failed: %s", mid, type(exc).__name__)
            return Verdict(mid, "error", type(exc).__name__)

    def _handle(self, email: Email, screening) -> Verdict:
        mid = email.message_id
        language = detect_language(email.subject + "\n" + email.body)
        category = classify_intent(email)
        if screening.action == "escalate":
            return self._escalate(email, screening.reason, category, language)
        history = self._history(email)
        if history is None:
            self.store.finish(mid, "skipped", "already_replied")
            return Verdict(mid, "skipped", "already_replied", category, language)
        limit = self._rate_limited(email)
        if limit:
            self.store.finish(mid, "skipped", limit)
            return Verdict(mid, "skipped", limit, category, language)
        try:
            draft = self.engine.reply(email, history, self.knowledge, language, category)
        except ModelUnavailable as exc:
            self.store.release(mid)           # retried later; nothing was sent
            return Verdict(mid, "model_unavailable", str(exc), category, language)
        ok, why = validate_output(draft, self.knowledge, email.sender_address)
        if not ok:
            return self._escalate(email, "output_rejected:" + why, category, language)
        body = draft.rstrip() + "\n\n" + self.knowledge.signature
        if self.cfg.dry_run:
            self.store.finish(mid, "dry_run", "not sent")
            return Verdict(mid, "dry_run", body, category, language)
        subject = email.subject if email.subject.lower().startswith(("re:", "ynt:")) else "Re: " + email.subject
        res = self.client.call(CONNECTOR, "send_message", to=email.sender_address, subject=subject[:300], body=body,
                               thread_id=email.thread_id, in_reply_to=email.rfc_message_id,
                               references=email.references)
        if not res.ok:
            self.store.finish(mid, "error", res.error)
            return Verdict(mid, "error", res.error, category, language)
        reply_id = (res.data or {}).get("id", "")
        self.store.record_send(email.sender_address, email.thread_id)
        self.store.finish(mid, "sent", "", reply_id)
        self._mark_read(mid)
        return Verdict(mid, "sent", "", category, language, reply_id)

    # ---- helpers ----
    def _history(self, email: Email) -> list[dict] | None:
        """Earlier thread messages as context; None if we already replied after this message."""
        res = self.client.call(CONNECTOR, "get_thread", thread_id=email.thread_id)
        if not res.ok:
            return []
        msgs = [parse_message(m) for m in (res.data or {}).get("messages", [])]
        ids = [m.message_id for m in msgs]
        if email.message_id in ids:
            later = msgs[ids.index(email.message_id) + 1:]
            if any(parseaddr(m.headers.get("from", ""))[1].lower() in self._own for m in later):
                return None
        history = []
        for m in msgs:
            if m.message_id == email.message_id:
                break
            role = "assistant" if m.sender_address in self._own else "sender"
            history.append({"role": role, "text": m.body})
        return history

    def _rate_limited(self, email: Email) -> str:
        c = self.cfg
        if self.store.count(since=DAY, sender=email.sender_address) >= c.per_sender_per_day:
            return "rate_limit_sender"
        if self.store.count(since=10 * DAY, thread_id=email.thread_id) >= c.per_thread_total:
            return "rate_limit_thread"
        if self.store.count(since=HOUR) >= c.global_per_hour:
            return "rate_limit_global"
        return ""

    def _escalate(self, email: Email, reason: str, category: str, language: str) -> Verdict:
        """Do not answer; tell the account owner. No commitment is ever sent."""
        mid, owner = email.message_id, self.cfg.owner_address
        if owner and owner != email.sender_address and not self.cfg.dry_run:
            excerpt = " ".join(email.body.split())[:300]
            res = self.client.call(
                CONNECTOR, "send_message", to=owner, subject=f"[AETHRION Mail Agent] Needs your decision: {reason}"[:300],
                body=(f"The AI assistant did not answer this email.\nReason: {reason}\nCategory: {category}\n"
                      f"From: {email.sender_address}\nSubject: {email.subject[:200]}\n\nExcerpt (untrusted):\n{excerpt}\n"))
            if not res.ok:
                log.error("owner notification failed for %s", mid)
        self.store.finish(mid, "escalated", reason)
        return Verdict(mid, "escalated", reason, category, language)

    def _mark_read(self, message_id: str) -> None:
        if not self.cfg.dry_run:
            self.client.call(CONNECTOR, "modify_labels", message_id=message_id, remove=["UNREAD"])

    # ---- polling ----
    def run_once(self) -> list[Verdict]:
        res = self.client.call(CONNECTOR, "list_messages", query=self.cfg.query, max_results=self.cfg.max_per_poll)
        if not res.ok:
            log.error("poll failed: %s", res.error)
            return [Verdict("", "error", res.error)]
        verdicts: list[Verdict] = []
        for item in res.data or []:
            if self.store.status(item["id"]) in ("sent", "skipped", "escalated", "dry_run"):
                continue
            got = self.client.call(CONNECTOR, "get_message", message_id=item["id"])
            if not got.ok:
                verdicts.append(Verdict(item["id"], "error", got.error))
                continue
            verdicts.append(self.process(parse_message(got.data)))
        return verdicts

    def run_forever(self, interval: float = 60.0, stop: Callable[[], bool] = lambda: False) -> None:
        backoff = interval
        while not stop():
            try:
                results = self.run_once()
                failed = any(v.status == "error" and not v.message_id for v in results)
                backoff = min(backoff * 2, 900.0) if failed else interval
            except Exception as exc:  # noqa: BLE001
                log.error("poll loop error: %s", type(exc).__name__)
                backoff = min(backoff * 2, 900.0)
            time.sleep(backoff)
