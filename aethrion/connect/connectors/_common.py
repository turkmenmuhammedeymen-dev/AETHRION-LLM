"""Helpers shared by connectors: REST calls with safe error mapping, MIME building, host checks."""
from __future__ import annotations

import base64
import ipaddress
import re
from email.message import EmailMessage
from typing import Any, Mapping

from aethrion.connect.core import InvalidRequest, NotConnected, ProviderError, ToolContext

_CRLF = re.compile(r"[\r\n]")


def api(ctx: ToolContext, method: str, url: str, *, json_body: Any = None, raw: bytes | None = None,
        content_type: str | None = None, text_limit: int = 500) -> Any:
    token = ctx.credentials.get("access_token", "")
    if not token:
        raise NotConnected("no access token")
    status, body = ctx.http.request(method, url, headers={"Authorization": "Bearer " + token},
                                    json_body=json_body, raw=raw, content_type=content_type,
                                    text_limit=text_limit)
    if status == 401:
        raise NotConnected("provider rejected the access token; reconnect the account")
    if status in (429, 500, 502, 503, 504):
        raise ProviderError(f"provider temporarily unavailable ({status})", status=status, retryable=True)
    if status >= 400:
        message = ""
        if isinstance(body, dict):
            err = body.get("error")
            message = (err.get("message") if isinstance(err, dict) else str(err or ""))[:160]
        raise ProviderError(f"provider error {status}: {message}".strip(), status=status)
    return body


def header_safe(name: str, value: str, limit: int = 998) -> str:
    """Reject header injection (CR/LF) instead of silently altering the value."""
    if not isinstance(value, str) or _CRLF.search(value) or len(value) > limit:
        raise InvalidRequest(f"invalid {name}")
    return value.strip()


_ADDR = re.compile(r"^[^\s@<>,;]+@[^\s@<>,;]+\.[^\s@<>,;]+$")


def check_address(value: str) -> str:
    value = header_safe("address", value, 320)
    if not _ADDR.match(value):
        raise InvalidRequest("invalid email address")
    return value


def build_mime(to: str, subject: str, body: str, in_reply_to: str = "", references: str = "",
               sender: str = "") -> EmailMessage:
    msg = EmailMessage()
    if sender:
        msg["From"] = check_address(sender)
    msg["To"] = check_address(to)
    msg["Subject"] = header_safe("subject", subject, 400)
    if in_reply_to:
        msg["In-Reply-To"] = header_safe("in_reply_to", in_reply_to)
        msg["References"] = header_safe("references", (references + " " + in_reply_to).strip(), 4000)
    msg["Auto-Submitted"] = "auto-replied" if in_reply_to else "auto-generated"
    msg.set_content(body)
    return msg


def b64url(msg: EmailMessage) -> str:
    return base64.urlsafe_b64encode(msg.as_bytes()).decode().rstrip("=")


def check_public_host(host: str) -> str:
    """SSRF guard for user-supplied IMAP/SMTP hosts: no loopback/private/link-local literals."""
    host = header_safe("host", host, 253).lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local") or host.endswith(".internal"):
        raise InvalidRequest("host not allowed")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        raise InvalidRequest("host not allowed")
    return host


def need(args: Mapping[str, Any], key: str, kind: type = str) -> Any:
    value = args.get(key)
    if not isinstance(value, kind) or (kind is str and not value):
        raise InvalidRequest(f"{key} is required")
    return value
