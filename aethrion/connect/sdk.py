"""Client interface for models and agents. Bound to one (user, principal); capability-based."""
from __future__ import annotations

from typing import Any

from aethrion.connect.core import ToolRequest, ToolResult
from aethrion.connect.manager import ConnectManager


class ConnectClient:
    def __init__(self, manager: ConnectManager, user_id: str, principal: str):
        self._manager, self.user_id, self.principal = manager, user_id, principal

    def available_tools(self, connector_id: str) -> list[str]:
        """Only tools this principal is actually permitted to call."""
        allowed = self._manager.permissions.allowed(self.user_id, self.principal, connector_id)
        return [t.name for t in self._manager.registry.get(connector_id).tools() if t.permission in allowed]

    def call(self, connector_id: str, tool: str, **arguments: Any) -> ToolResult:
        return self._manager.call(ToolRequest(self.user_id, self.principal, connector_id, tool, arguments))

    def new_event(self, connector_id: str, event_id: str) -> bool:
        return self._manager.events.claim(self.user_id, connector_id, event_id)

    def finish_event(self, connector_id: str, event_id: str, ok: bool) -> None:
        self._manager.events.finish(self.user_id, connector_id, event_id, ok)
