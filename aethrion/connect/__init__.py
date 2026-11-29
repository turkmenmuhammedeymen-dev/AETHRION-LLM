"""AETHRION CONNECT: first-party integration infrastructure (not a model).

Models and agents reach external applications only through ``ConnectClient``; every call is
validated, permission-checked, executed with vault-held credentials and audited.
"""
from __future__ import annotations

import os
from pathlib import Path

from aethrion.connect.audit import AuditLogger
from aethrion.connect.auth import AuthManager
from aethrion.connect.connectors import builtin_connectors
from aethrion.connect.core import Permission, ToolRequest, ToolResult
from aethrion.connect.events import EventManager
from aethrion.connect.http import Http
from aethrion.connect.manager import ConnectManager
from aethrion.connect.permissions import PermissionManager
from aethrion.connect.registry import Connector, ConnectorRegistry
from aethrion.connect.sdk import ConnectClient
from aethrion.connect.vault import TokenVault

__all__ = ["ConnectClient", "ConnectManager", "Connector", "ConnectorRegistry", "Permission",
           "ToolRequest", "ToolResult", "build_manager"]


def build_manager(data_dir: str | Path | None = None, http: Http | None = None, key: str | None = None,
                  env: dict | None = None, connectors=None) -> ConnectManager:
    """Assemble CONNECT with sqlite state under ``data_dir`` (``AETHRION_CONNECT_DIR``)."""
    root = Path(data_dir or os.environ.get("AETHRION_CONNECT_DIR", "connect_data"))
    root.mkdir(parents=True, exist_ok=True)
    vault = TokenVault(root / "vault.sqlite", key=key)
    http = http or Http()
    auth = AuthManager(vault, root / "oauth.sqlite", http=http, env=env)
    registry = ConnectorRegistry()
    for c in (connectors if connectors is not None else builtin_connectors()):
        registry.register(c)
    return ConnectManager(registry, vault, PermissionManager(root / "permissions.sqlite"),
                          AuditLogger(root / "audit.sqlite"), auth, EventManager(root / "events.sqlite"), http)
