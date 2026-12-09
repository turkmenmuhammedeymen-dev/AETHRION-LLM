"""Connector SDK and tool router used by CHAT, agents and specialist models.

Models never build ConnectorRequest objects or see credentials: they ask the router for an action by
name and the router derives the only operation/scope pair the allowlist permits for that action.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Mapping

from .contracts import ConnectorPermissionDenied, ConnectorPrincipal, ConnectorRequest, Operation
from .service import ACTION_SCOPES, ConnectService

# Capability-based defaults: which providers each model/agent may even request (grants still required).
ACTOR_PROVIDERS: dict[str, frozenset[str]] = {
    "chat": frozenset({"google_calendar"}),
    "email_agent": frozenset({"gmail", "outlook", "imap_smtp"}),
    "document": frozenset({"google_drive"}),
    "research": frozenset({"google_drive"}),
    "code": frozenset({"google_drive"}),
}


@dataclass(frozen=True)
class ToolSpec:
    provider: str
    action: str
    operation: str
    resource_scope: str
    granted: bool


class ConnectClient:
    """Per-user, per-actor client. The actor is fixed by trusted code, never by model output."""

    def __init__(self, service: ConnectService, user_id: str, actor_id: str):
        self.service = service
        self.principal = ConnectorPrincipal(user_id, actor_id)

    def _allowed_providers(self) -> frozenset[str]:
        return ACTOR_PROVIDERS.get(self.principal.actor_id, frozenset())

    def tools(self) -> list[ToolSpec]:
        """Actions this actor may request, with whether the user has granted each one."""
        installed = set(self.service.registry.available())
        specs = []
        for (provider, action), (operation, scope) in sorted(ACTION_SCOPES.items()):
            if provider in installed and provider in self._allowed_providers():
                granted = self.service.has_permission(self.principal, provider, Operation(operation), scope)
                specs.append(ToolSpec(provider, action, operation, scope, granted))
        return specs

    def call(self, provider: str, action: str, payload: Mapping[str, Any] | None = None,
             *, idempotency_key: str | None = None) -> dict[str, Any]:
        if provider not in self._allowed_providers():
            raise ConnectorPermissionDenied(
                f"Actor '{self.principal.actor_id}' is not allowed to use provider '{provider}'.")
        required = self.service.action_scope(provider, action)
        if required is None:
            raise ConnectorPermissionDenied(f"Unknown connector action: {provider}.{action}")
        operation, scope = required
        request = ConnectorRequest(
            provider=provider, operation=Operation(operation), action=action, resource_scope=scope,
            payload=dict(payload or {}), idempotency_key=idempotency_key or str(uuid.uuid4()),
        )
        return dict(self.service.execute(self.principal, request).data)
