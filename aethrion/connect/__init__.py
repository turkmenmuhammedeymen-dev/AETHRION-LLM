"""AETHRION CONNECT: first-party, permission-gated application integration core."""

from .contracts import ConnectorPrincipal, ConnectorRequest, ConnectorResult, Operation
from .registry import ConnectorRegistry
from .service import ConnectService
from .store import ConnectStore
from .oauth import OAuthManager, OAuthError
from .google_workspace import GoogleWorkspaceAdapter, MicrosoftGraphAdapter
from .runtime import build_connect_service
from .imap_smtp import IMAPSMTPAdapter
from .sdk import ConnectClient, ToolSpec
from .events import EventManager

__all__ = [
    "ConnectService", "ConnectStore", "ConnectorPrincipal", "ConnectorRegistry",
    "ConnectorRequest", "ConnectorResult", "Operation", "OAuthManager", "OAuthError",
    "GoogleWorkspaceAdapter", "MicrosoftGraphAdapter", "IMAPSMTPAdapter", "build_connect_service",
    "ConnectClient", "ToolSpec", "EventManager",
]
