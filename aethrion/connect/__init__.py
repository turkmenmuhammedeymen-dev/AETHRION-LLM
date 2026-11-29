"""AETHRION CONNECT: first-party, permission-gated application integration core."""

from .contracts import ConnectorPrincipal, ConnectorRequest, ConnectorResult, Operation
from .registry import ConnectorRegistry
from .service import ConnectService
from .store import ConnectStore
from .oauth import OAuthManager, OAuthError
from .google_workspace import GoogleWorkspaceAdapter, MicrosoftGraphAdapter
from .runtime import build_connect_service

__all__ = [
    "ConnectService", "ConnectStore", "ConnectorPrincipal", "ConnectorRegistry",
    "ConnectorRequest", "ConnectorResult", "Operation", "OAuthManager", "OAuthError",
    "GoogleWorkspaceAdapter", "MicrosoftGraphAdapter", "build_connect_service",
]
