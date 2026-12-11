"""Permission-enforced connector execution. Provider payloads are never model instructions."""
from __future__ import annotations

import uuid
import time
from typing import Any, Callable

from .contracts import (
    ConnectorAlreadyProcessing, ConnectorCredentialMissing, ConnectorCredentialExpired,
    ConnectorRateLimited, ConnectorError,
    ConnectorPermissionDenied, ConnectorPrincipal, ConnectorRequest, ConnectorResult, Operation,
)
from .registry import ConnectorRegistry
from .store import ConnectStore


ACTION_SCOPES = {
    ("gmail", "list_messages"): ("read", "mailbox:read"),
    ("gmail", "get_thread"): ("read", "mailbox:read"),
    ("gmail", "create_draft"): ("draft", "mailbox:draft"),
    ("gmail", "send_message"): ("send", "mailbox:send"),
    ("gmail", "reply_to_thread"): ("send", "mailbox:send"),
    ("gmail", "modify_labels"): ("modify", "mailbox:modify"),
    ("gmail", "trash_message"): ("delete", "mailbox:delete"),
    ("outlook", "list_messages"): ("read", "mailbox:read"),
    ("outlook", "get_message"): ("read", "mailbox:read"),
    ("outlook", "create_draft"): ("draft", "mailbox:draft"),
    ("outlook", "send_message"): ("send", "mailbox:send"),
    ("outlook", "reply_to_thread"): ("send", "mailbox:send"),
    ("outlook", "modify_message"): ("modify", "mailbox:modify"),
    ("outlook", "delete_message"): ("delete", "mailbox:delete"),
    ("google_calendar", "list_events"): ("read", "calendar:read"),
    ("google_calendar", "create_event"): ("modify", "calendar:modify"),
    ("google_calendar", "update_event"): ("modify", "calendar:modify"),
    ("google_calendar", "delete_event"): ("delete", "calendar:delete"),
    ("outlook_calendar", "list_events"): ("read", "calendar:read"),
    ("outlook_calendar", "create_event"): ("modify", "calendar:modify"),
    ("outlook_calendar", "update_event"): ("modify", "calendar:modify"),
    ("outlook_calendar", "delete_event"): ("delete", "calendar:delete"),
    ("google_drive", "list_files"): ("read", "drive:read"),
    ("google_drive", "get_file"): ("read", "drive:read"),
    ("google_drive", "create_folder"): ("modify", "drive:modify"),
    ("google_drive", "update_file_metadata"): ("modify", "drive:modify"),
    ("google_drive", "upload_file"): ("modify", "drive:modify"),
    ("google_drive", "download_file"): ("read", "drive:read"),
    ("google_drive", "delete_file"): ("delete", "drive:delete"),
    ("imap_smtp", "verify_connection"): ("read", "mailbox:read"),
    ("imap_smtp", "list_messages"): ("read", "mailbox:read"),
    ("imap_smtp", "get_message"): ("read", "mailbox:read"),
    ("imap_smtp", "create_draft"): ("draft", "mailbox:draft"),
    ("imap_smtp", "send_message"): ("send", "mailbox:send"),
    ("imap_smtp", "mark_read"): ("modify", "mailbox:modify"),
    ("imap_smtp", "delete_message"): ("delete", "mailbox:delete"),
}

BUILTIN_PROVIDERS = frozenset(provider for provider, _ in ACTION_SCOPES)


class ConnectService:
    """Shared tool execution service; callers must pass a trusted authenticated principal."""

    def __init__(
        self,
        store: ConnectStore,
        registry: ConnectorRegistry,
        *,
        credential_refresher: Callable[[ConnectorPrincipal, str], Any] | None = None,
    ):
        self.store = store
        self.registry = registry
        self.credential_refresher = credential_refresher

    def action_scope(self, provider: str, action: str) -> tuple[str, str] | None:
        """Fixed allowlist for built-in providers; registered custom adapters must declare action_scopes."""
        if (provider, action) in ACTION_SCOPES:
            return ACTION_SCOPES[(provider, action)]
        if provider in BUILTIN_PROVIDERS:
            return None
        try:
            declared = getattr(self.registry.resolve(provider), "action_scopes", None) or {}
        except Exception:
            return None
        value = declared.get(action)
        if (isinstance(value, tuple) and len(value) == 2 and value[0] in {op.value for op in Operation}
                and isinstance(value[1], str) and value[1].strip()):
            return value
        return None

    def connect_credential(self, principal: ConnectorPrincipal, provider: str, credential: dict[str, Any]) -> None:
        """Persist provider credentials only after a provider OAuth flow validates them."""
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        if not isinstance(credential, dict) or not credential:
            raise ValueError("A non-empty credential object is required.")
        self.store.put_credential(principal.user_id, provider, "oauth", credential)
        self.store.record_audit(
            str(uuid.uuid4()), principal.user_id, provider, "modify", "connect_account",
            "success", {"credential_stored": True, "actor_id": principal.actor_id},
        )

    def disconnect(self, principal: ConnectorPrincipal, provider: str) -> bool:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        removed = self.store.delete_credential(principal.user_id, provider)
        revoked_grants = self.store.revoke_provider_grants(principal.user_id, provider)
        self.store.record_audit(
            str(uuid.uuid4()), principal.user_id, provider, "modify", "disconnect_account",
            "success", {"credential_removed": removed, "grants_revoked": revoked_grants, "actor_id": principal.actor_id},
        )
        return removed

    def grant(self, principal: ConnectorPrincipal, provider: str, operation: str, resource_scope: str) -> None:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        self.store.grant(principal.user_id, provider, operation, resource_scope, principal.actor_id)

    def revoke(self, principal: ConnectorPrincipal, provider: str, operation: str, resource_scope: str) -> bool:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        return self.store.revoke(principal.user_id, provider, operation, resource_scope, principal.actor_id)

    def has_permission(self, principal: ConnectorPrincipal, provider: str, operation: Operation, resource_scope: str) -> bool:
        if not isinstance(principal, ConnectorPrincipal) or not isinstance(operation, Operation):
            raise TypeError("A trusted principal and typed Operation are required.")
        return self.store.has_grant(
            principal.user_id, provider, operation.value, resource_scope, principal.actor_id
        )

    def consume_rate_limit(
        self, principal: ConnectorPrincipal, provider: str, bucket_key: str,
        *, limit: int, window_seconds: int,
    ) -> bool:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        return self.store.consume_rate_limit(
            principal.user_id, provider, f"{principal.actor_id}:{bucket_key}",
            limit=limit, window_seconds=window_seconds
        )

    def execute(self, principal: ConnectorPrincipal, request: ConnectorRequest) -> ConnectorResult:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted ConnectorPrincipal is required.")
        if not isinstance(request, ConnectorRequest):
            raise TypeError("A typed ConnectorRequest is required.")
        request_id = str(uuid.uuid4())
        required = self.action_scope(request.provider, request.action)
        if required is None or required != (request.operation.value, request.resource_scope):
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "denied", {"reason": "invalid_action_scope_pair", "actor_id": principal.actor_id},
            )
            raise ConnectorPermissionDenied("Connector action, operation and resource scope do not match the allowlist.")
        if not self.store.has_grant(
            principal.user_id, request.provider, request.operation.value, request.resource_scope, principal.actor_id
        ):
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "denied", {"reason": "missing_exact_permission", "actor_id": principal.actor_id},
            )
            raise ConnectorPermissionDenied("The user has not granted this exact connector operation and scope.")
        adapter = self.registry.resolve(request.provider)
        limit = 10 if request.operation is Operation.SEND else (20 if request.operation in {Operation.MODIFY, Operation.DELETE} else 60)
        if not self.store.consume_rate_limit(
            principal.user_id, request.provider, f"{principal.actor_id}:{request.action}",
            limit=limit, window_seconds=60,
        ):
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "rate_limited", {"actor_id": principal.actor_id},
            )
            raise ConnectorRateLimited("Connector action rate limit exceeded; retry later.")
        credential = self.store.get_credential(principal.user_id, request.provider)
        if credential is None:
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "unavailable", {"reason": "credential_missing", "actor_id": principal.actor_id},
            )
            raise ConnectorCredentialMissing("The provider account is not connected.")
        expires_at = credential.get("expires_at")
        if expires_at is not None:
            if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
                raise ConnectorCredentialExpired("Stored provider token expiry metadata is invalid.")
            if float(expires_at) <= time.time() + 60:
                if self.credential_refresher is None:
                    raise ConnectorCredentialExpired("Provider token is expired and automatic refresh is not configured.")
                try:
                    self.credential_refresher(principal, request.provider)
                    credential = self.store.get_credential(principal.user_id, request.provider)
                except Exception as exc:
                    raise ConnectorCredentialExpired("Provider token refresh failed; reconnect the account.") from exc
                if credential is None or not isinstance(credential.get("access_token"), str):
                    raise ConnectorCredentialExpired("Provider token refresh did not produce a usable access token.")
        status = self.store.reserve_idempotency(
            principal.user_id, request.provider, request.idempotency_key, request_id
        )
        if status in {"pending", "completed"}:
            raise ConnectorAlreadyProcessing("Duplicate execution suppressed; this idempotency key is already reserved or completed.")
        if status == "failed":
            raise ConnectorAlreadyProcessing("This idempotency key previously failed; use a new key after review.")
        try:
            try:
                result = adapter.execute(
                    operation=request.operation,
                    action=request.action,
                    payload=dict(request.payload),
                    credential=credential,
                    user_id=principal.user_id,
                )
            except ConnectorCredentialExpired:
                if self.credential_refresher is None:
                    raise
                self.credential_refresher(principal, request.provider)
                credential = self.store.get_credential(principal.user_id, request.provider)
                if credential is None:
                    raise ConnectorCredentialExpired("Provider credential disappeared during refresh.")
                result = adapter.execute(
                    operation=request.operation,
                    action=request.action,
                    payload=dict(request.payload),
                    credential=credential,
                    user_id=principal.user_id,
                )
            if not isinstance(result, dict):
                raise ConnectorError("Connector adapter returned an invalid result.")
            import json
            rendered_result = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
            if len(rendered_result.encode("utf-8")) > 64_000:
                raise ConnectorError("Connector adapter result exceeds the 64 KiB response budget.")
            forbidden_keys = {"accesstoken", "refreshtoken", "idtoken", "clientsecret",
                              "password", "authorization", "setcookie", "cookie", "apikey", "secretkey"}
            def reject_secret_fields(value: Any) -> None:
                if isinstance(value, dict):
                    for key, child in value.items():
                        normalized = "".join(ch for ch in key.lower() if ch.isalnum()) if isinstance(key, str) else ""
                        if normalized in forbidden_keys:
                            raise ConnectorError("Connector adapter attempted to return credential material.")
                        reject_secret_fields(child)
                elif isinstance(value, list):
                    for child in value:
                        reject_secret_fields(child)
            reject_secret_fields(result)
            # Cache only the adapter result for idempotent replay. Provider adapters
            # must avoid including credentials or secret headers in their result.
            self.store.finish_idempotency(
                principal.user_id, request.provider, request.idempotency_key, "completed"
            )
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "success", {"result_keys": sorted(result)[:30], "actor_id": principal.actor_id},
            )
            return ConnectorResult(request.provider, request.action, request.operation, result, request_id)
        except Exception as exc:
            self.store.finish_idempotency(
                principal.user_id, request.provider, request.idempotency_key, "failed"
            )
            self.store.record_audit(
                request_id, principal.user_id, request.provider, request.operation.value,
                request.action, "failed", {"error_type": type(exc).__name__, "actor_id": principal.actor_id},
            )
            raise
