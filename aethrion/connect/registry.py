"""Connector base class and registry. Add a connector by registering it; models are not touched."""
from __future__ import annotations

from typing import Iterable

from aethrion.connect.core import InvalidRequest, Permission, ToolSpec, check_id


class Connector:
    """Subclass and set the class attributes, then implement ``tools``."""
    id: str = ""
    name: str = ""
    provider: str | None = None            # OAuth provider key, or None (e.g. IMAP password auth)
    scopes: dict[Permission, tuple[str, ...]] = {}   # provider scopes needed per permission

    def tools(self) -> list[ToolSpec]:  # pragma: no cover - abstract
        raise NotImplementedError

    def tool(self, name: str) -> ToolSpec | None:
        return next((t for t in self.tools() if t.name == name), None)

    def scopes_for(self, permissions: Iterable[Permission]) -> list[str]:
        out: list[str] = []
        for p in permissions:
            for s in self.scopes.get(p, ()):
                if s not in out:
                    out.append(s)
        return out


class ConnectorRegistry:
    def __init__(self) -> None:
        self._connectors: dict[str, Connector] = {}

    def register(self, connector: Connector) -> None:
        check_id("connector", connector.id)
        if connector.id in self._connectors:
            raise InvalidRequest(f"connector {connector.id} already registered")
        names = [t.name for t in connector.tools()]
        if len(names) != len(set(names)):
            raise InvalidRequest("duplicate tool names")
        for t in connector.tools():
            if not isinstance(t.permission, Permission) or t.handler is None:
                raise InvalidRequest(f"tool {t.name} needs a permission and a handler")
        self._connectors[connector.id] = connector

    def get(self, connector_id: str) -> Connector:
        try:
            return self._connectors[connector_id]
        except KeyError:
            raise InvalidRequest("unknown connector") from None

    def all(self) -> list[Connector]:
        return [self._connectors[k] for k in sorted(self._connectors)]
