"""ConnectManager: the single choke point for every external action.

Order of checks for each request: validate -> permission -> connection -> execute -> audit.
Models never see credentials; handlers receive them only inside ``ToolContext``.
"""
from __future__ import annotations

from typing import Any, Mapping

from aethrion.connect.audit import AuditLogger
from aethrion.connect.auth import AuthManager
from aethrion.connect.core import (ConnectError, InvalidRequest, NotConnected, Permission, PermissionDenied,
                                   ProviderError, ToolContext, ToolRequest, ToolResult, check_id, redact)
from aethrion.connect.events import EventManager
from aethrion.connect.http import Http
from aethrion.connect.permissions import PermissionManager
from aethrion.connect.registry import Connector, ConnectorRegistry
from aethrion.connect.vault import TokenVault

MAX_ARG_CHARS = 200_000
_SCALARS = (str, int, float, bool, type(None))


def _validate_value(value: Any, depth: int = 0) -> None:
    if depth > 5:
        raise InvalidRequest("arguments nested too deeply")
    if isinstance(value, _SCALARS):
        if isinstance(value, str) and len(value) > MAX_ARG_CHARS:
            raise InvalidRequest("argument too large")
        return
    if isinstance(value, (list, tuple)):
        if len(value) > 500:
            raise InvalidRequest("list too long")
        for v in value:
            _validate_value(v, depth + 1)
        return
    if isinstance(value, Mapping):
        for k, v in value.items():
            if not isinstance(k, str):
                raise InvalidRequest("argument keys must be strings")
            _validate_value(v, depth + 1)
        return
    raise InvalidRequest("unsupported argument type")


class ConnectManager:
    def __init__(self, registry: ConnectorRegistry, vault: TokenVault, permissions: PermissionManager,
                 audit: AuditLogger, auth: AuthManager, events: EventManager, http: Http | None = None):
        self.registry, self.vault, self.permissions = registry, vault, permissions
        self.audit, self.auth, self.events = audit, auth, events
        self.http = http or auth.http

    # ---- account connection (explicit user action) ----
    def begin_connect(self, user_id: str, connector_id: str, permissions: list[Permission]) -> str:
        check_id("user", user_id)
        connector = self.registry.get(connector_id)
        if connector.provider is None:
            raise InvalidRequest("this connector uses password/app-password login; use connect_password")
        scopes = connector.scopes_for(permissions)
        if not scopes:
            raise InvalidRequest("no provider scopes for the requested permissions")
        url = self.auth.begin(user_id, connector_id, connector.provider, scopes)
        self.audit.log(user_id, "user", connector_id, "connect_begin", "ok", {"permissions": [p.value for p in permissions]})
        return url

    def complete_connect(self, state: str, code: str, connector_id: str) -> tuple[str, str]:
        connector = self.registry.get(connector_id)
        user_id, bound = self.auth.complete(state, code, connector.provider or "")
        if bound != connector_id:
            self.vault.delete(user_id, bound)
            raise InvalidRequest("state does not match connector")
        self.audit.log(user_id, "user", connector_id, "connect_complete", "ok")
        return user_id, connector_id

    def complete_oauth(self, state: str, code: str) -> tuple[str, str]:
        """Finish a connection from the provider redirect (connector is read from the stored state)."""
        live = self.auth.peek(state)
        if live is None:
            raise InvalidRequest("invalid or expired authorization state")
        return self.complete_connect(state, code, live[1])

    def connect_password(self, user_id: str, connector_id: str, credentials: Mapping[str, Any]) -> None:
        connector = self.registry.get(connector_id)
        if connector.provider is not None:
            raise InvalidRequest("this connector uses OAuth")
        self.vault.put(user_id, connector_id, dict(credentials))
        self.audit.log(user_id, "user", connector_id, "connect_complete", "ok")

    def disconnect(self, user_id: str, connector_id: str) -> bool:
        removed = self.vault.delete(user_id, connector_id)
        self.permissions.revoke(user_id, connector_id=connector_id)
        self.audit.log(user_id, "user", connector_id, "disconnect", "ok" if removed else "noop")
        return removed

    def status(self, user_id: str) -> list[dict]:
        connected = set(self.vault.list_connections(user_id))
        out = []
        for c in self.registry.all():
            out.append({"connector": c.id, "name": c.name, "connected": c.id in connected,
                        "tools": [{"name": t.name, "permission": t.permission.value, "description": t.description}
                                  for t in c.tools()]})
        return out

    # ---- tool execution ----
    def call(self, request: ToolRequest) -> ToolResult:
        user, principal, cid = request.user_id, request.principal, request.connector_id
        try:
            check_id("user", user); check_id("principal", principal)
            connector = self.registry.get(cid)
            spec = connector.tool(request.tool)
            if spec is None:
                raise InvalidRequest("unknown tool")
            args = dict(request.arguments or {})
            allowed = set(spec.required) | set(spec.optional)
            unknown = set(args) - allowed
            if unknown:
                raise InvalidRequest("unexpected arguments: " + ", ".join(sorted(unknown)))
            missing = [r for r in spec.required if r not in args]
            if missing:
                raise InvalidRequest("missing arguments: " + ", ".join(missing))
            _validate_value(args)
            self.permissions.require(user, principal, cid, spec.permission)
            credentials = self._credentials(connector, user)
        except PermissionDenied as exc:
            self.audit.log(user, principal, cid, request.tool, "denied", {"reason": str(exc)})
            return ToolResult(False, error=str(exc))
        except ConnectError as exc:
            self.audit.log(user, principal, cid, request.tool, "invalid", {"reason": str(exc)})
            return ToolResult(False, error=str(exc))
        try:
            data = spec.handler(ToolContext(user, cid, credentials, self.http), args)
        except ConnectError as exc:
            self.audit.log(user, principal, cid, request.tool, "error", {"reason": str(exc)})
            return ToolResult(False, error=str(exc))
        except Exception as exc:  # noqa: BLE001 - never leak internals/credentials
            self.audit.log(user, principal, cid, request.tool, "error", {"reason": type(exc).__name__})
            return ToolResult(False, error="connector failure: " + type(exc).__name__)
        self.audit.log(user, principal, cid, request.tool, "ok", {"args": redact(_summ(args))})
        return ToolResult(True, data=data)

    def _credentials(self, connector: Connector, user_id: str) -> Mapping[str, Any]:
        if connector.provider is not None:
            return {"access_token": self.auth.access_token(user_id, connector.id)}
        creds = self.vault.get(user_id, connector.id)
        if creds is None:
            raise NotConnected(f"{connector.id} is not connected")
        return creds


def _summ(args: Mapping[str, Any]) -> dict:
    """Audit only argument names and short scalars, never message bodies."""
    return {k: (v if isinstance(v, (int, float, bool)) else f"<{type(v).__name__}:{len(v) if hasattr(v, '__len__') else 0}>")
            for k, v in args.items()}
