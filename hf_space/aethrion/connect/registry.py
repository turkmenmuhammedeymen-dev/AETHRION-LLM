"""Allowlisted provider adapter registry; no prompt-selected dynamic imports."""
from __future__ import annotations

from typing import Any, Protocol

from .contracts import ConnectorError, Operation


class ConnectorAdapter(Protocol):
    provider_id: str

    def execute(
        self,
        *,
        operation: Operation,
        action: str,
        payload: dict[str, Any],
        credential: dict[str, Any],
        user_id: str,
    ) -> dict[str, Any]: ...


class ConnectorRegistry:
    """Explicit registry of reviewed provider adapters."""

    def __init__(self) -> None:
        self._adapters: dict[str, ConnectorAdapter] = {}

    def register(self, adapter: ConnectorAdapter, *, replace: bool = False) -> None:
        provider = getattr(adapter, "provider_id", None)
        if not isinstance(provider, str) or not provider.strip() or len(provider) > 80:
            raise ValueError("Adapter provider_id must be a non-empty identifier.")
        if not callable(getattr(adapter, "execute", None)):
            raise TypeError("Connector adapter must implement execute().")
        if provider in self._adapters and not replace:
            raise ValueError(f"Connector adapter already registered: {provider}")
        self._adapters[provider] = adapter

    def resolve(self, provider: str) -> ConnectorAdapter:
        adapter = self._adapters.get(provider)
        if adapter is None:
            raise ConnectorError(f"Connector provider is not installed: {provider}")
        return adapter

    def available(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))
