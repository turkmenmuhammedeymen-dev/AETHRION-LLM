"""Inbox polling for EMAIL_AGENT: new mail -> EmailAgent.process -> follow-up actions, all via CONNECT.

The poller adds no new capabilities: every mailbox action is a CONNECT request that needs its own exact
grant (mailbox:read, mailbox:send, mailbox:modify). Duplicate replies are prevented by CONNECT idempotency
keys (``email-agent-reply:<message id>``), which also survive restarts; a send that failed is *not* retried
automatically (CONNECT refuses the failed key) - the owner is notified instead.
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from email.utils import parseaddr
from typing import Callable, Mapping

from aethrion.connect.contracts import ConnectorError, ConnectorRequest, Operation
from aethrion.email_agent import EmailAgent, EmailAgentResult, EmailMessage

log = logging.getLogger("aethrion.email_poller")

DEFAULT_QUERY = "in:inbox is:unread -category:promotions -category:social newer_than:7d"
FINAL_STATUSES = {"sent", "suppressed", "duplicate_suppressed"}
ESCALATE_STATUSES = {"review_required", "generation_rejected", "send_failed"}
RETRY_LATER = {"model_unavailable", "generation_failed", "permission_required", "rate_limited"}

_QUOTE_START = re.compile(
    r"^(on .{5,120} wrote:|.{0,80}tarihinde .{3,120} yazdı:|-{2,}\s*(original message|forwarded message)\s*-{2,})\s*$",
    re.IGNORECASE,
)


def strip_quoted(text: str) -> str:
    """Remove quoted history so the model only sees what the sender newly wrote."""
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if _QUOTE_START.match(stripped) and lines:
            break
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def to_email_message(item: Mapping, own_address: str) -> EmailMessage:
    subject = " ".join(str(item.get("subject", "")).split())[:2000]
    return EmailMessage(
        message_id=str(item["message_id"]), thread_id=str(item["thread_id"]),
        from_address=str(item.get("from_address", "")),
        to_address=str(item.get("to_address") or own_address),
        subject=subject, body=strip_quoted(str(item.get("body_text", ""))),
        headers=dict(item.get("headers") or {}), has_attachments=bool(item.get("has_attachments")),
        body_truncated=bool(item.get("body_truncated")),
    )


@dataclass
class PollReport:
    message_id: str
    status: str
    reason: str = ""


@dataclass
class EmailPoller:
    agent: EmailAgent
    owner_address: str = ""
    query: str = DEFAULT_QUERY
    max_messages: int = 20
    clock: Callable[[], float] = time.time
    _notified: set = field(default_factory=set)

    # ---- CONNECT helpers (each call carries its own exact grant) ----
    def _call(self, operation: Operation, action: str, scope: str, payload: dict, key: str | None = None):
        request = ConnectorRequest(
            provider=self.agent.provider, operation=operation, action=action, resource_scope=scope,
            payload=payload, idempotency_key=key or f"email-poll:{action}:{uuid.uuid4().hex}",
        )
        return self.agent.connect.execute(self.agent.principal, request).data

    def _mark_read(self, message_id: str) -> None:
        try:
            self._call(Operation.MODIFY, "modify_labels", "mailbox:modify",
                       {"message_id": message_id, "remove_label_ids": ["UNREAD"]})
        except ConnectorError as exc:
            log.warning("could not mark %s read: %s", message_id, type(exc).__name__)

    def _notify_owner(self, message: EmailMessage, result: EmailAgentResult) -> None:
        owner = parseaddr(self.owner_address)[1].lower()
        if not owner or owner == parseaddr(message.from_address)[1].lower() or message.message_id in self._notified:
            return
        excerpt = " ".join(message.body.split())[:300]
        body = (f"The EMSYLLIS AI Assistant did not answer this email automatically.\n"
                f"Status: {result.status}\nReason: {result.reason}\nFrom: {parseaddr(message.from_address)[1]}\n"
                f"Subject: {message.subject[:200]}\n\nExcerpt (untrusted content):\n{excerpt}\n")
        try:
            self._call(Operation.SEND, "send_message", "mailbox:send",
                       {"to": owner, "subject": f"[AETHRION Mail Agent] Needs your decision: {result.status}"[:300],
                        "body_text": body},
                       key=f"email-agent-escalation:{message.message_id}")
        except ConnectorError as exc:
            log.warning("owner notification not sent for %s: %s", message.message_id, type(exc).__name__)
        self._notified.add(message.message_id)

    # ---- one polling pass ----
    def poll_once(self) -> list[PollReport]:
        listing = self._call(Operation.READ, "list_messages", "mailbox:read",
                             {"query": self.query, "max_results": min(max(self.max_messages, 1), 100)})
        reports: list[PollReport] = []
        threads: dict[str, list] = {}
        for ref in listing.get("messages", []):
            mid, tid = ref["message_id"], ref["thread_id"]
            try:
                if tid not in threads:
                    threads[tid] = self._call(Operation.READ, "get_thread", "mailbox:read", {"thread_id": tid})["messages"]
                reports.append(self._handle(mid, tid, threads[tid]))
            except ConnectorError as exc:
                log.error("message %s failed: %s", mid, type(exc).__name__)
                reports.append(PollReport(mid, "error", type(exc).__name__))
        return reports

    def _handle(self, mid: str, tid: str, thread: list) -> PollReport:
        own = self.agent.own_addresses
        index = next((i for i, m in enumerate(thread) if m["message_id"] == mid), None)
        if index is None:
            return PollReport(mid, "skipped", "message_not_in_recent_thread")
        if any(parseaddr(m.get("from_address", ""))[1].lower() in own for m in thread[index + 1:]):
            self._mark_read(mid)                       # we (or the owner) already answered after this message
            return PollReport(mid, "skipped", "already_replied")
        message = to_email_message(thread[index], own[0])
        prior = [to_email_message(m, own[0]) for m in thread[:index]]
        result = self.agent.process(message, thread=prior)
        if result.status in FINAL_STATUSES:
            self._mark_read(mid)
        elif result.status in ESCALATE_STATUSES:
            self._notify_owner(message, result)
            self._mark_read(mid)
        return PollReport(mid, result.status, result.reason or "")

    def run_forever(self, interval: float = 60.0, stop: Callable[[], bool] = lambda: False) -> None:
        delay = interval
        while not stop():
            try:
                reports = self.poll_once()
                delay = interval
                for r in reports:
                    log.info("message=%s status=%s", r.message_id, r.status)
            except ConnectorError as exc:
                log.error("poll failed: %s", type(exc).__name__)
                delay = min(delay * 2, 900.0)
            time.sleep(delay)
