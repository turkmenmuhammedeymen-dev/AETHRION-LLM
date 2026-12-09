"""Event manager: delivers provider events (new mail, calendar change, file change) exactly once."""
from __future__ import annotations

import uuid
from typing import Any, Callable, Mapping

from .store import ConnectStore

EventHandler = Callable[[str, Mapping[str, Any]], None]


class EventManager:
    """Per-user durable de-duplication via the CONNECT idempotency table; handlers get untrusted data."""

    def __init__(self, store: ConnectStore):
        self.store = store
        self._handlers: dict[tuple[str, str], list[EventHandler]] = {}

    def subscribe(self, provider: str, event_type: str, handler: EventHandler) -> None:
        if not callable(handler):
            raise TypeError("handler must be callable")
        self._handlers.setdefault((provider, event_type), []).append(handler)

    def publish(self, user_id: str, provider: str, event_type: str, event_id: str,
                data: Mapping[str, Any]) -> str:
        """Return 'delivered', 'duplicate' or 'no_subscribers'. Failed deliveries are not retried silently."""
        handlers = self._handlers.get((provider, event_type), [])
        if not handlers:
            return "no_subscribers"
        key = f"event:{event_type}:{event_id}"
        status = self.store.reserve_idempotency(user_id, provider, key, str(uuid.uuid4()))
        if status in {"pending", "completed", "failed"}:
            return "duplicate"
        try:
            for handler in handlers:
                handler(user_id, dict(data))
        except Exception as exc:
            self.store.finish_idempotency(user_id, provider, key, "failed")
            self.store.record_audit(str(uuid.uuid4()), user_id, provider, "read", f"event:{event_type}",
                                    "failed", {"error_type": type(exc).__name__})
            raise
        self.store.finish_idempotency(user_id, provider, key, "completed")
        self.store.record_audit(str(uuid.uuid4()), user_id, provider, "read", f"event:{event_type}",
                                "success", {"event_id_present": True})
        return "delivered"
