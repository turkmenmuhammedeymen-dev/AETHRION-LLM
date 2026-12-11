"""Construct the allowlisted CONNECT runtime used by API and native agents."""
from __future__ import annotations

from typing import Any

from .oauth import OAuthManager
from .google_workspace import GoogleWorkspaceAdapter, MicrosoftCalendarAdapter, MicrosoftGraphAdapter
from .providers.gmail import GmailAdapter
from .imap_smtp import IMAPSMTPAdapter
from .registry import ConnectorRegistry
from .service import ConnectService
from .store import ConnectStore


def build_connect_service(*, store: ConnectStore | None = None, http_client: Any = None) -> ConnectService:
    """Build one permission-enforcing service with official provider adapters."""
    selected_store = store or ConnectStore.from_environment()
    registry = ConnectorRegistry()
    oauth = OAuthManager(selected_store, http_client=http_client)
    registry.register(GmailAdapter(selected_store, oauth, http_client=http_client))
    for provider in ("google_calendar", "google_drive"):
        registry.register(GoogleWorkspaceAdapter(provider, client=http_client))
    registry.register(MicrosoftGraphAdapter(client=http_client))
    registry.register(MicrosoftCalendarAdapter(client=http_client))
    registry.register(IMAPSMTPAdapter())
    return ConnectService(
        selected_store,
        registry,
        credential_refresher=oauth.refresh,
    )
