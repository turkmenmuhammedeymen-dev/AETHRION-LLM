"""Permission-enforced connector execution. Provider payloads are never model instructions."""
from __future__ import annotations

import uuid
from typing import Any

from .contracts import (
    ConnectorAlreadyProcessing, ConnectorCredentialMissing, ConnectorError,
    ConnectorPermissionDenied, ConnectorPrincipal, ConnectorRequest, ConnectorResult,
)
from .registry import ConnectorRegistry
from .store import ConnectStore


class ConnectService:
    """Shared tool execution service; callers must pass a trusted authenticated principal."""

    def __init__(self, store: ConnectStore, registry: ConnectorRegistry):
        self.store = store
        self.registry = registry

    def connect_credential(self, principal: ConnectorPrincipal, provider: str, credential: dict[str, Any]) -> None:
        """Persist provider credentials only after a provider OAuth flow validates them."""
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        if not isinstance(credential, dict) or not credential:
            raise ValueError("A non-empty credential object is required.")
        self.store.put_credential(principal.user_id, provider, "oauth", credential)
        self.store.record_audit(
            str(uuid.uuid4()), principal.user_id, provider, "modify", "connect_account",
            "success", {"credential_stored": True},
        )

    def disconnect(self, principal: ConnectorPrincipal, provider: str) -> bool:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        removed = self.store.delete_credential(principal.user_id, provider)
        self.store.record_audit(
            str(uuid.uuid4()), principal.user_id, provider, "modify", "disconnect_account",
            "success", {"credential_removed": removed},
        )
        return removed

    def grant(self, principal: ConnectorPrincipal, provider: str, operation: str, resource_scope: str) -> None:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        self.store.grant(principal.user_id, provider, operation, resource_scope)

    def revoke(self, principal: ConnectorPrincipal, provider: str, operation: str, resource_scope: str) -> bool:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        return self.store.revoke(principal.user_id, provider, operation, resource_scope)

    def execute(self, principal: ConnectorPrincipal, request: ConnectorRequest) -> ConnectorResult:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        if not isinstance(request, ConnectorRequest):
            raise TypeError("A typed ConnectorRequest is required.")
        request_id = str(uuid.uuid4())
        if not self.store.has_grant(
            principal.user_id, request.provider, request.operation.value, request.resource_scope
        ):
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "denied", {"reason": "missing_exact_permission"},
            )
            raise ConnectorPermissionDenied("The user has not granted this exact connector operation and scope.")
        adapter = self.registry.resolve(request.provider)
        credential = self.store.get_credential(principal.user_id, request.provider)
        if credential is None:
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "unavailable", {"reason": "credential_missing"},
            )
            raise ConnectorCredentialMissing("The provider account is not connected.")
        status, cached = self.store.reserve_idempotency(
            principal.user_id, request.provider, request.idempotency_key, request_id
        )
        if status == "completed" and isinstance(cached, dict):
            return ConnectorResult(request.provider, request.action, request.operation, cached, request_id)
        if status in {"pending", "completed"}:
            raise ConnectorAlreadyProcessing("This idempotency key is already reserved or completed.")
        if status == "failed":
            raise ConnectorAlreadyProcessing("This idempotency key previously failed; use a new key after review.")
        try:
            result = adapter.execute(
                operation=request.operation,
                action=request.action,
                payload=dict(request.payload),
                credential=credential,
                user_id=principal.user_id,
            )
            if not isinstance(result, dict):
                raise ConnectorError("Connector adapter returned an invalid result.")
            # Cache only the adapter result for idempotent replay. Provider adapters
            # must avoid including credentials or secret headers in their result.
            self.store.finish_idempotency(
                principal.user_id, request.provider, request.idempotency_key, "completed", result
            )
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "success", {"result_keys": sorted(result)[:30]},
            )
            return ConnectorResult(request.provider, request.action, request.operation, result, request_id)
        except Exception as exc:
            self.store.finish_idempotency(
                principal.user_id, request.provider, request.idempotency_key, "failed", None
            )
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "failed", {"error_type": type(exc).__name__},
            )
            raise
