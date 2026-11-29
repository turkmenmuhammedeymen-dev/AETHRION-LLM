"""Typed contracts shared by AETHRION CONNECT adapters and callers."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class Operation(str, Enum):
    READ = "read"
    DRAFT = "draft"
    SEND = "send"
    MODIFY = "modify"
    DELETE = "delete"


@dataclass(frozen=True)
class ConnectorPrincipal:
    """Authenticated user identity supplied by a trusted application auth layer."""

    user_id: str
    actor_id: str = "chat"

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, str) or not self.user_id.strip() or len(self.user_id) > 200:
            raise ValueError("user_id must be a non-empty authenticated subject of at most 200 characters.")
        import re
        if not isinstance(self.actor_id, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", self.actor_id):
            raise ValueError("actor_id must be a trusted lowercase model or agent identifier.")


@dataclass(frozen=True)
class ConnectorRequest:
    """A single typed connector operation; payloads are untrusted external data."""

    provider: str
    operation: Operation
    action: str
    resource_scope: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""

    def __post_init__(self) -> None:
        for field_name in ("provider", "action", "resource_scope", "idempotency_key"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise ValueError(f"{field_name} must be a non-empty string of at most 200 characters.")
        if not isinstance(self.operation, Operation):
            raise TypeError("operation must be an Operation.")
        if not isinstance(self.payload, Mapping):
            raise TypeError("payload must be a mapping.")
        if len(repr(self.payload)) > 64_000:
            raise ValueError("Connector payload exceeds the 64 KiB safety budget.")


@dataclass(frozen=True)
class ConnectorResult:
    provider: str
    action: str
    operation: Operation
    data: Mapping[str, Any]
    request_id: str


class ConnectorError(RuntimeError):
    """Base error for connector execution and policy failures."""


class ConnectorPermissionDenied(ConnectorError):
    """The authenticated user has not granted the exact requested capability."""


class ConnectorAlreadyProcessing(ConnectorError):
    """An identical idempotency key is already being processed."""


class ConnectorCredentialMissing(ConnectorError):
    """No encrypted credential is stored for this user and provider."""


class ConnectorCredentialExpired(ConnectorError):
    """The provider rejected an expired token and refresh was unavailable or failed."""


class ConnectorRateLimited(ConnectorError):
    """The actor exceeded the persistent per-user/provider action rate limit."""


class ConnectorUnavailable(ConnectorError):
    """No adapter is registered for the requested provider."""
