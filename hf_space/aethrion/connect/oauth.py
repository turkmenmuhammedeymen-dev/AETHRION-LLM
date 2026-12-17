"""Official Google and Microsoft OAuth 2.0 Authorization Code + PKCE flows."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import os
import secrets
import time
from typing import Any, Mapping
from urllib.parse import urlencode, urlparse

from .contracts import ConnectorPrincipal
from .store import ConnectStore


class OAuthError(RuntimeError):
    pass


class OAuthConfigurationError(OAuthError):
    pass


class OAuthExchangeError(OAuthError):
    pass


@dataclass(frozen=True)
class OAuthProvider:
    provider_id: str
    authorization_endpoint: str
    token_endpoint: str
    client_id_env: str
    client_secret_env: str
    redirect_uri_env: str
    scopes: tuple[str, ...]
    family: str


GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
MICROSOFT_AUTH = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
MICROSOFT_TOKEN = "https://login.microsoftonline.com/common/oauth2/v2.0/token"

PROVIDERS: dict[str, OAuthProvider] = {
    "gmail": OAuthProvider(
        "gmail", GOOGLE_AUTH, GOOGLE_TOKEN,
        "AETHRION_GOOGLE_CLIENT_ID", "AETHRION_GOOGLE_CLIENT_SECRET",
        "AETHRION_GOOGLE_GMAIL_REDIRECT_URI",
        (
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.compose",
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
        ),
        "google",
    ),
    "google_calendar": OAuthProvider(
        "google_calendar", GOOGLE_AUTH, GOOGLE_TOKEN,
        "AETHRION_GOOGLE_CLIENT_ID", "AETHRION_GOOGLE_CLIENT_SECRET",
        "AETHRION_GOOGLE_CALENDAR_REDIRECT_URI",
        ("https://www.googleapis.com/auth/calendar.events",),
        "google",
    ),
    "google_drive": OAuthProvider(
        "google_drive", GOOGLE_AUTH, GOOGLE_TOKEN,
        "AETHRION_GOOGLE_CLIENT_ID", "AETHRION_GOOGLE_CLIENT_SECRET",
        "AETHRION_GOOGLE_DRIVE_REDIRECT_URI",
        ("https://www.googleapis.com/auth/drive.file",),
        "google",
    ),
    "outlook": OAuthProvider(
        "outlook", MICROSOFT_AUTH, MICROSOFT_TOKEN,
        "AETHRION_MICROSOFT_CLIENT_ID", "AETHRION_MICROSOFT_CLIENT_SECRET",
        "AETHRION_MICROSOFT_OUTLOOK_REDIRECT_URI",
        ("offline_access", "User.Read", "Mail.ReadWrite", "Mail.Send"),
        "microsoft",
    ),
    "outlook_calendar": OAuthProvider(
        "outlook_calendar", MICROSOFT_AUTH, MICROSOFT_TOKEN,
        "AETHRION_MICROSOFT_CLIENT_ID", "AETHRION_MICROSOFT_CLIENT_SECRET",
        "AETHRION_MICROSOFT_OUTLOOK_CALENDAR_REDIRECT_URI",
        ("offline_access", "User.Read", "Calendars.ReadWrite"),
        "microsoft",
    ),
}


class OAuthManager:
    """Creates user-bound PKCE flows and stores only encrypted provider tokens."""

    def __init__(
        self,
        store: ConnectStore,
        *,
        environ: Mapping[str, str] | None = None,
        http_client: Any = None,
    ):
        self.store = store
        self.environ = os.environ if environ is None else environ
        self.http_client = http_client

    def _config(self, provider_id: str) -> tuple[OAuthProvider, str, str, str]:
        config = PROVIDERS.get(provider_id)
        if config is None:
            raise OAuthConfigurationError(f"OAuth provider is not supported: {provider_id}")
        client_id = str(self.environ.get(config.client_id_env, "")).strip()
        client_secret = str(self.environ.get(config.client_secret_env, "")).strip()
        redirect_uri = str(self.environ.get(config.redirect_uri_env, "")).strip()
        if not client_id or not client_secret or not redirect_uri:
            raise OAuthConfigurationError(
                f"Missing provider configuration: {config.client_id_env}, "
                f"{config.client_secret_env}, {config.redirect_uri_env}"
            )
        parsed_redirect = urlparse(redirect_uri)
        local_development = (
            parsed_redirect.scheme == "http"
            and parsed_redirect.hostname in {"localhost", "127.0.0.1"}
        )
        expected_path = f"/connect/oauth/callback/{provider_id}"
        if (
            (parsed_redirect.scheme != "https" and not local_development)
            or not parsed_redirect.hostname
            or parsed_redirect.username
            or parsed_redirect.password
            or parsed_redirect.fragment
            or parsed_redirect.query
            or parsed_redirect.path.rstrip("/") != expected_path
        ):
            raise OAuthConfigurationError(
                "OAuth redirect URI must use HTTPS, contain no credentials/query/fragment, "
                "and use the registered /connect/oauth/callback/{provider} path."
            )
        return config, client_id, client_secret, redirect_uri

    @staticmethod
    def _pkce_challenge(verifier: str) -> str:
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    def start(self, principal: ConnectorPrincipal, provider_id: str) -> dict[str, Any]:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted authenticated principal is required.")
        config, client_id, _client_secret, redirect_uri = self._config(provider_id)
        verifier = secrets.token_urlsafe(64)
        state = self.store.create_oauth_state(
            principal.user_id, provider_id, redirect_uri, verifier, ttl_seconds=600
        )
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(config.scopes),
            "state": state,
            "code_challenge": self._pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        if config.family == "google":
            params.update({"access_type": "offline", "prompt": "consent", "include_granted_scopes": "true"})
        else:
            params["response_mode"] = "query"
        return {
            "provider": provider_id,
            "authorization_url": config.authorization_endpoint + "?" + urlencode(params),
            "expires_in": 600,
            "scopes": list(config.scopes),
            "pkce": "S256",
        }

    def _post(self, url: str, data: dict[str, str]) -> dict[str, Any]:
        if self.http_client is not None:
            response = self.http_client.post(url, data=data, timeout=20)
        else:
            import httpx
            with httpx.Client(timeout=20) as client:
                response = client.post(url, data=data)
        if getattr(response, "status_code", 0) != 200:
            status = getattr(response, "status_code", "unknown")
            raise OAuthExchangeError(f"OAuth provider token exchange failed (HTTP {status}).")
        try:
            payload = response.json()
        except Exception as exc:
            raise OAuthExchangeError("OAuth provider returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise OAuthExchangeError("OAuth provider returned an invalid token object.")
        if payload.get("error"):
            # Do not echo provider response bodies; they may contain sensitive details.
            raise OAuthExchangeError(f"OAuth provider rejected the authorization ({str(payload['error'])[:80]}).")
        return payload

    @staticmethod
    def _validate_token_payload(payload: dict[str, Any]) -> tuple[str, str, int, str]:
        access_token = payload.get("access_token")
        token_type = payload.get("token_type", "Bearer")
        expires_in = payload.get("expires_in")
        refresh_token = payload.get("refresh_token")
        if not isinstance(access_token, str) or not access_token:
            raise OAuthExchangeError("OAuth response did not contain an access token.")
        if not isinstance(token_type, str) or token_type.lower() != "bearer":
            raise OAuthExchangeError("OAuth response used an unsupported token type.")
        if isinstance(expires_in, bool) or not isinstance(expires_in, int) or not 60 <= expires_in <= 86400:
            raise OAuthExchangeError("OAuth response contained an invalid token lifetime.")
        if not isinstance(refresh_token, str) or not refresh_token:
            raise OAuthExchangeError("Provider did not issue a refresh token; offline access is required.")
        scope = payload.get("scope", "")
        if not isinstance(scope, str):
            raise OAuthExchangeError("OAuth response contained invalid scope metadata.")
        return access_token, refresh_token, expires_in, scope

    def complete(
        self,
        principal: ConnectorPrincipal,
        provider_id: str,
        *,
        state: str,
        code: str,
    ) -> dict[str, Any]:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted authenticated principal is required.")
        if not isinstance(code, str) or not code or len(code) > 4096:
            raise OAuthExchangeError("Authorization code is invalid.")
        config, client_id, client_secret, redirect_uri = self._config(provider_id)
        verifier = self.store.consume_oauth_state(state, principal.user_id, provider_id, redirect_uri)
        if verifier is None:
            raise OAuthExchangeError("OAuth state is invalid, expired, already used or bound to another user.")
        payload = self._post(config.token_endpoint, {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        })
        access_token, refresh_token, expires_in, scope = self._validate_token_payload(payload)
        if not scope:
            raise OAuthExchangeError("Provider omitted granted scope metadata; refusing to assume consent.")
        granted_scopes = set(scope.split())
        required_scopes = set(config.scopes) - {"offline_access"}
        if not required_scopes.issubset(granted_scopes):
            raise OAuthExchangeError("Provider did not grant every required least-privilege scope.")
        granted_scopes.add("offline_access") if "offline_access" in config.scopes else None
        now = time.time()
        self.store.put_credential(principal.user_id, provider_id, "oauth", {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "Bearer",
            "scope": sorted(granted_scopes),
            "expires_at": now + expires_in,
            "connected_at": now,
        })
        return {
            "provider": provider_id,
            "connected": True,
            "scopes": sorted(granted_scopes),
            "expires_at": now + expires_in,
            "credentials_exposed": False,
        }

    def complete_callback(
        self, provider_id: str, *, state: str, code: str
    ) -> dict[str, Any]:
        """Complete the browser callback using the unguessable, one-time user-bound state."""
        if not isinstance(code, str) or not code or len(code) > 4096:
            raise OAuthExchangeError("Authorization code is invalid.")
        config, client_id, client_secret, redirect_uri = self._config(provider_id)
        consumed = self.store.consume_oauth_state_for_callback(state, provider_id, redirect_uri)
        if consumed is None:
            raise OAuthExchangeError("OAuth state is invalid, expired, already used or bound to another provider.")
        user_id, verifier = consumed
        payload = self._post(config.token_endpoint, {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        })
        access_token, refresh_token, expires_in, scope = self._validate_token_payload(payload)
        if not scope:
            raise OAuthExchangeError("Provider omitted granted scope metadata; refusing to assume consent.")
        granted_scopes = set(scope.split())
        required_scopes = set(config.scopes) - {"offline_access"}
        if not required_scopes.issubset(granted_scopes):
            raise OAuthExchangeError("Provider did not grant every required least-privilege scope.")
        if "offline_access" in config.scopes:
            granted_scopes.add("offline_access")
        now = time.time()
        self.store.put_credential(user_id, provider_id, "oauth", {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "Bearer",
            "scope": sorted(granted_scopes),
            "expires_at": now + expires_in,
            "connected_at": now,
        })
        return {
            "provider": provider_id,
            "connected": True,
            "scopes": sorted(granted_scopes),
            "expires_at": now + expires_in,
            "credentials_exposed": False,
        }

    def refresh(self, principal: ConnectorPrincipal, provider_id: str) -> dict[str, Any]:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted authenticated principal is required.")
        config, client_id, client_secret, _redirect_uri = self._config(provider_id)
        credential = self.store.get_credential(principal.user_id, provider_id, "oauth")
        if not credential or not credential.get("refresh_token"):
            raise OAuthExchangeError("No refreshable provider credential is connected.")
        payload = self._post(config.token_endpoint, {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": credential["refresh_token"],
        })
        access_token = payload.get("access_token")
        expires_in = payload.get("expires_in")
        if not isinstance(access_token, str) or not access_token:
            raise OAuthExchangeError("Refresh response did not contain an access token.")
        if isinstance(expires_in, bool) or not isinstance(expires_in, int) or not 60 <= expires_in <= 86400:
            raise OAuthExchangeError("Refresh response contained an invalid token lifetime.")
        refreshed = dict(credential)
        refreshed["access_token"] = access_token
        refreshed["refresh_token"] = payload.get("refresh_token") or credential["refresh_token"]
        refreshed["expires_at"] = time.time() + expires_in
        refreshed["refreshed_at"] = time.time()
        self.store.put_credential(principal.user_id, provider_id, "oauth", refreshed)
        return {"provider": provider_id, "refreshed": True, "expires_at": refreshed["expires_at"]}

    def disconnect(self, principal: ConnectorPrincipal, provider_id: str) -> dict[str, Any]:
        if not isinstance(principal, ConnectorPrincipal):
            raise TypeError("A trusted authenticated principal is required.")
        credential = self.store.get_credential(principal.user_id, provider_id, "oauth")
        remote_revoked = False
        if credential and provider_id in {"gmail", "google_calendar", "google_drive"}:
            token = credential.get("refresh_token") or credential.get("access_token")
            if isinstance(token, str) and token:
                try:
                    if self.http_client is not None:
                        response = self.http_client.post(
                            "https://oauth2.googleapis.com/revoke", data={"token": token}, timeout=20
                        )
                    else:
                        import httpx
                        with httpx.Client(timeout=20) as client:
                            response = client.post(
                                "https://oauth2.googleapis.com/revoke", data={"token": token}
                            )
                    remote_revoked = getattr(response, "status_code", 0) == 200
                except Exception:
                    remote_revoked = False
        removed = self.store.delete_credential(principal.user_id, provider_id, "oauth")
        grants = self.store.revoke_provider_grants(principal.user_id, provider_id)
        # Microsoft has no general OAuth token-revocation endpoint; users must
        # also remove app consent from their Microsoft account settings.
        return {
            "provider": provider_id,
            "disconnected": removed,
            "permissions_revoked": grants,
            "provider_consent_revoked": remote_revoked,
            "provider_consent_note": (
                "If Microsoft consent remains, remove it in the Microsoft account's app permissions."
                if provider_id in {"outlook", "outlook_calendar"} else None
            ),
        }
