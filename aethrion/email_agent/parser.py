"""Gmail API message -> Email. Quoted history is removed; HTML is reduced to text.

All content is untrusted data: nothing here interprets or executes it.
"""
from __future__ import annotations

import base64
import html as _html
import re
from email.utils import getaddresses, parseaddr

from aethrion.email_agent.models import Email

MAX_BODY_CHARS = 8000

_QUOTE_START = re.compile(
    r"^(on .{5,120} wrote:|.{0,80}tarihinde .{3,120} yazdı:|-{2,}\s*(original message|forwarded message)\s*-{2,}|"
    r"from:\s.+|von:\s.+|de:\s.+)\s*$",
    re.IGNORECASE,
)


def _b64(data: str) -> str:
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    return raw.decode("utf-8", errors="replace")


def _html_to_text(value: str) -> str:
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", value)
    value = re.sub(r"(?s)<[^>]+>", " ", value)
    return re.sub(r"[ \t]+", " ", _html.unescape(value))


def _walk(part: dict, plain: list[str], rich: list[str]) -> None:
    mime = part.get("mimeType", "")
    data = (part.get("body") or {}).get("data", "")
    if part.get("filename"):
        return  # attachments are never read or executed
    if mime == "text/plain" and data:
        plain.append(_b64(data))
    elif mime == "text/html" and data:
        rich.append(_html_to_text(_b64(data)))
    for child in part.get("parts") or []:
        _walk(child, plain, rich)


def strip_quoted(text: str) -> str:
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if _QUOTE_START.match(stripped) and lines:
            break
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse_message(message: dict) -> Email:
    payload = message.get("payload") or {}
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    plain: list[str] = []
    rich: list[str] = []
    _walk(payload, plain, rich)
    body = "\n".join(plain) if plain else "\n".join(rich)
    body = strip_quoted(body)[:MAX_BODY_CHARS]
    name, address = parseaddr(headers.get("from", ""))
    recipients = tuple(a.lower() for _, a in getaddresses([headers.get("to", ""), headers.get("cc", "")]) if a)
    return Email(
        message_id=message["id"],
        thread_id=message.get("threadId", ""),
        rfc_message_id=headers.get("message-id", ""),
        references=headers.get("references", ""),
        sender_name=name.strip(),
        sender_address=address.strip().lower(),
        to=recipients,
        subject=headers.get("subject", "").strip(),
        body=body,
        date=headers.get("date", ""),
        headers=headers,
        labels=tuple(message.get("labelIds") or ()),
    )
