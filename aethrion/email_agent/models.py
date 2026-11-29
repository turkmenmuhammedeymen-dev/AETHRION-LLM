"""Plain data types shared by the mail agent modules."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Email:
    message_id: str            # Gmail message id (used for idempotency)
    thread_id: str
    rfc_message_id: str        # RFC 5322 Message-ID header (for In-Reply-To)
    references: str
    sender_name: str
    sender_address: str
    to: tuple[str, ...]
    subject: str
    body: str                  # plain text, quoted history removed
    date: str = ""
    headers: dict = field(default_factory=dict)   # lower-cased header name -> value
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class Verdict:
    """Outcome of processing one message."""
    message_id: str
    status: str                # sent | skipped | escalated | model_unavailable | error | dry_run | duplicate
    reason: str = ""
    category: str = ""
    language: str = ""
    reply_id: str = ""
