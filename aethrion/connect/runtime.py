"""Construct the allowlisted CONNECT runtime used by API and native agents."""
from __future__ import annotations

from typing import Any

from .oauth import OAuthManager
from .providers import GoogleWorkspaceAdapter, MicrosoftGraphAdapter
from .registry import ConnectorRegistry
from .service import ConnectService
from .store import ConnectStore


def build_connect_service(*, store: ConnectStore | None = None, http_client: Any = None) -> ConnectService:
    """Build one permission-enforcing service with official provider adapters."""
    selected_store = store or ConnectStore.from_environment()
    registry = ConnectorRegistry()
    for provider in ("gmail", "google_calendar", "google_drive"):
        registry.register(GoogleWorkspaceAdapter(provider, client=http_client))
    registry.register(MicrosoftGraphAdapter(client=http_client))
    oauth = OAuthManager(selected_store, http_client=http_client)
    return ConnectService(
        selected_store,
        registry,
        credential_refresher=oauth.refresh,
    )
