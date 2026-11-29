"""AETHRION CONNECT: first-party, permission-gated application integration core."""

from .contracts import ConnectorPrincipal, ConnectorRequest, ConnectorResult, Operation
from .registry import ConnectorRegistry
from .service import ConnectService
from .store import ConnectStore
from .oauth import OAuthManager, OAuthError

__all__ = [
    "ConnectService", "ConnectStore", "ConnectorPrincipal", "ConnectorRegistry",
    "ConnectorRequest", "ConnectorResult", "Operation", "OAuthManager", "OAuthError",
]
