"""OAuth 2.0 authorization-code + PKCE flow with refresh, using official provider endpoints.

Account connection requires an explicit user action: ``begin`` creates a single-use, expiring
``state`` bound to one user; ``complete`` only stores tokens for that user.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import sqlite3
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

from aethrion.connect.core import ConnectError, InvalidRequest, NotConnected, Permission, ProviderError
from aethrion.connect.http import Http
from aethrion.connect.vault import TokenVault

PROVIDERS: dict[str, dict[str, str]] = {
    "google": {
        "auth_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_url": "https://oauth2.googleapis.com/token",
        "client_id_env": "AETHRION_GOOGLE_CLIENT_ID",
        "client_secret_env": "AETHRION_GOOGLE_CLIENT_SECRET",
    },
    "microsoft": {
        "auth_url": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "token_url": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        "client_id_env": "AETHRION_MS_CLIENT_ID",
        "client_secret_env": "AETHRION_MS_CLIENT_SECRET",
    },
}
REDIRECT_ENV = "AETHRION_CONNECT_REDIRECT_URI"
STATE_TTL = 600.0
REFRESH_SKEW = 90.0


class AuthManager:
    def __init__(self, vault: TokenVault, db_path: str | Path, http: Http | None = None,
                 env: dict[str, str] | None = None, clock: Callable[[], float] = time.time):
        self.vault = vault
        self.http = http or Http()
        self.env = env if env is not None else os.environ
        self.clock = clock
        self._path = str(db_path)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS oauth_state (state TEXT PRIMARY KEY, user_id TEXT, "
                       "connector_id TEXT, verifier TEXT, scopes TEXT, expires REAL)")

    def _db(self):
        return sqlite3.connect(self._path, timeout=10)

    def _client(self, provider: str) -> tuple[str, str]:
        cfg = PROVIDERS[provider]
        cid, secret = self.env.get(cfg["client_id_env"], ""), self.env.get(cfg["client_secret_env"], "")
        if not cid:
            raise ConnectError(f"{cfg['client_id_env']} is not configured")
        return cid, secret

    def begin(self, user_id: str, connector_id: str, provider: str, scopes: list[str]) -> str:
        if provider not in PROVIDERS:
            raise InvalidRequest("unknown provider")
        redirect = self.env.get(REDIRECT_ENV, "")
        if not redirect.startswith("https://") and not redirect.startswith("http://localhost"):
            raise ConnectError(f"{REDIRECT_ENV} must be an https URL (or http://localhost)")
        client_id, _ = self._client(provider)
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        with self._lock, self._db() as db:
            db.execute("INSERT INTO oauth_state VALUES (?,?,?,?,?,?)",
                       (state, user_id, connector_id, verifier, " ".join(scopes), self.clock() + STATE_TTL))
        params = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code",
                  "scope": " ".join(scopes), "state": state, "code_challenge": challenge,
                  "code_challenge_method": "S256"}
        if provider == "google":
            params.update({"access_type": "offline", "prompt": "consent"})
        return PROVIDERS[provider]["auth_url"] + "?" + urllib.parse.urlencode(params)

    def peek(self, state: str) -> tuple[str, str] | None:
        """(user_id, connector_id) for a live state, without consuming it."""
        with self._lock, self._db() as db:
            row = db.execute("SELECT user_id,connector_id,expires FROM oauth_state WHERE state=?", (state,)).fetchone()
        return (row[0], row[1]) if row and row[2] >= self.clock() else None

    def complete(self, state: str, code: str, provider: str) -> tuple[str, str]:
        """Exchange ``code``; returns (user_id, connector_id). State is single-use."""
        with self._lock, self._db() as db:
            row = db.execute("SELECT user_id,connector_id,verifier,scopes,expires FROM oauth_state WHERE state=?",
                             (state,)).fetchone()
            db.execute("DELETE FROM oauth_state WHERE state=?", (state,))
        if row is None or row[4] < self.clock():
            raise InvalidRequest("invalid or expired authorization state")
        user_id, connector_id, verifier, scopes, _ = row
        client_id, secret = self._client(provider)
        form = {"grant_type": "authorization_code", "code": code, "client_id": client_id,
                "redirect_uri": self.env.get(REDIRECT_ENV, ""), "code_verifier": verifier}
        if secret:
            form["client_secret"] = secret
        status, body = self.http.request("POST", PROVIDERS[provider]["token_url"], form=form)
        if status != 200 or not isinstance(body, dict) or "access_token" not in body:
            raise ProviderError("token exchange failed", status=status)
        self.vault.put(user_id, connector_id, {
            "provider": provider, "access_token": body["access_token"],
            "refresh_token": body.get("refresh_token", ""), "scopes": scopes,
            "expires_at": self.clock() + float(body.get("expires_in", 3600)),
        })
        return user_id, connector_id

    def access_token(self, user_id: str, connector_id: str) -> str:
        """Return a valid access token, refreshing safely when it is about to expire."""
        creds = self.vault.get(user_id, connector_id)
        if creds is None:
            raise NotConnected(f"{connector_id} is not connected")
        if creds.get("access_token") and creds.get("expires_at", 0) - REFRESH_SKEW > self.clock():
            return creds["access_token"]
        refresh = creds.get("refresh_token", "")
        if not refresh:
            raise NotConnected("access expired and no refresh token; reconnect the account")
        provider = creds["provider"]
        client_id, secret = self._client(provider)
        form = {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id}
        if secret:
            form["client_secret"] = secret
        status, body = self.http.request("POST", PROVIDERS[provider]["token_url"], form=form)
        if status in (400, 401) and isinstance(body, dict) and body.get("error") in ("invalid_grant", "invalid_client"):
            self.vault.delete(user_id, connector_id)  # revoked upstream: drop stale credentials
            raise NotConnected("authorization was revoked; reconnect the account")
        if status != 200 or not isinstance(body, dict) or "access_token" not in body:
            raise ProviderError("token refresh failed", status=status, retryable=status >= 500 or status == 429)
        creds = dict(creds)
        creds["access_token"] = body["access_token"]
        creds["refresh_token"] = body.get("refresh_token", refresh)
        creds["expires_at"] = self.clock() + float(body.get("expires_in", 3600))
        self.vault.put(user_id, connector_id, creds)
        return creds["access_token"]
