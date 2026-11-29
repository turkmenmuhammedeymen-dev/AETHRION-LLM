"""Tiny stdlib HTTP transport (official provider endpoints only). Injectable for tests."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Mapping

from aethrion.connect.core import ProviderError

ALLOWED_HOSTS = (
    "oauth2.googleapis.com", "accounts.google.com", "gmail.googleapis.com", "www.googleapis.com",
    "login.microsoftonline.com", "graph.microsoft.com",
)


class Http:
    """``request`` returns ``(status, parsed_json_or_text)``; raises ProviderError on transport failure.

    Only allow-listed provider hosts over https are reachable, so a malicious value in an
    email or file can never redirect credentials to another server.
    """

    def __init__(self, timeout: float = 20.0, allowed_hosts: tuple[str, ...] = ALLOWED_HOSTS):
        self.timeout = timeout
        self.allowed_hosts = allowed_hosts

    def request(self, method: str, url: str, headers: Mapping[str, str] | None = None,
                json_body: Any = None, form: Mapping[str, str] | None = None,
                raw: bytes | None = None, content_type: str | None = None,
                text_limit: int = 500) -> tuple[int, Any]:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in self.allowed_hosts:
            raise ProviderError("host not allowed")
        data = None
        hdrs = dict(headers or {})
        if json_body is not None:
            data = json.dumps(json_body).encode()
            hdrs["Content-Type"] = "application/json"
        elif form is not None:
            data = urllib.parse.urlencode(form).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        if raw is not None:
            data = raw
            hdrs["Content-Type"] = content_type or "application/octet-stream"
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 - host allow-listed
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ProviderError("network error", retryable=True) from exc
        try:
            body: Any = json.loads(raw) if raw else {}
        except ValueError:
            body = raw.decode("utf-8", errors="replace")[:text_limit]
        return status, body
