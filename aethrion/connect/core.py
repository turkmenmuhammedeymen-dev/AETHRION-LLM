"""AETHRION CONNECT core types. CONNECT is shared infrastructure, not a model."""
from __future__ import annotations

import enum
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping


class Permission(str, enum.Enum):
    """Separate capabilities; a grant for one never implies another."""
    READ = "read"
    DRAFT = "draft"
    SEND = "send"
    MODIFY = "modify"
    DELETE = "delete"


class ConnectError(RuntimeError):
    """Base error. Messages never contain credentials."""


class NotConnected(ConnectError):
    pass


class PermissionDenied(ConnectError):
    pass


class InvalidRequest(ConnectError):
    pass


class ProviderError(ConnectError):
    def __init__(self, message: str, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class VaultError(ConnectError):
    pass


_ID = re.compile(r"^[A-Za-z0-9_.@:+-]{1,128}$")


def check_id(kind: str, value: str) -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise InvalidRequest(f"invalid {kind}")
    return value


@dataclass(frozen=True)
class ToolSpec:
    """One tool a connector exposes. ``permission`` is mandatory and enforced by the manager."""
    name: str
    permission: Permission
    description: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    handler: Callable[["ToolContext", Mapping[str, Any]], Any] | None = None


@dataclass(frozen=True)
class ToolContext:
    """What a connector handler receives. Credentials exist only here, never in prompts/logs."""
    user_id: str
    connector_id: str
    credentials: Mapping[str, Any]
    http: Any = None
    clock: Callable[[], float] | None = None


@dataclass(frozen=True)
class ToolRequest:
    user_id: str
    principal: str            # the model/agent asking, e.g. "email_agent", "chat"
    connector_id: str
    tool: str
    arguments: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Any = None
    error: str = ""


SECRET_KEYS = ("access_token", "refresh_token", "client_secret", "password", "authorization",
               "api_key", "token", "secret", "code_verifier")


def redact(value: Any, _depth: int = 0) -> Any:
    """Recursively mask secret-looking keys; used by the audit logger and error paths."""
    if _depth > 6:
        return "[truncated]"
    if isinstance(value, Mapping):
        return {k: ("[redacted]" if any(s in str(k).lower() for s in SECRET_KEYS) else redact(v, _depth + 1))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value[:50]]
    if isinstance(value, str):
        text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}", r"\1[redacted]", value)
        text = re.sub(r"\b(ya29\.|1//|hf_|sk-)[A-Za-z0-9._-]{8,}", r"\1[redacted]", text)
        return text[:500]
    return value
