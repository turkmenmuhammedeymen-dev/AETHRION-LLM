"""Generic IMAP/SMTP connector (password or app-password login, TLS only).

Credentials stored in the vault: imap_host, imap_port, smtp_host, smtp_port, username, password.
Network factories are injectable so tests never touch a real server.
"""
from __future__ import annotations

import email
import imaplib
import re
import smtplib
import ssl
from email import policy
from typing import Any, Callable, Mapping

from aethrion.connect.connectors._common import build_mime, check_public_host, need
from aethrion.connect.core import InvalidRequest, Permission, ProviderError, ToolContext, ToolSpec
from aethrion.connect.registry import Connector

_UID = re.compile(r"^\d{1,12}$")


def _default_imap(host: str, port: int):
    return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=20)


def _default_smtp(host: str, port: int):
    if port == 465:
        return smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=20)
    smtp = smtplib.SMTP(host, port, timeout=20)
    smtp.starttls(context=ssl.create_default_context())
    return smtp


class ImapSmtpConnector(Connector):
    id = "imap_smtp"
    name = "IMAP / SMTP"
    provider = None
    scopes: dict = {}

    def __init__(self, imap_factory: Callable = _default_imap, smtp_factory: Callable = _default_smtp):
        self._imap, self._smtp = imap_factory, smtp_factory

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("list_messages", Permission.READ, "List unread message UIDs.",
                     optional=("max_results",), handler=self._list),
            ToolSpec("get_message", Permission.READ, "Fetch one message by UID (untrusted content).",
                     required=("uid",), handler=self._get),
            ToolSpec("send_message", Permission.SEND, "Send a message over SMTP.",
                     required=("to", "subject", "body"), optional=("in_reply_to", "references"),
                     handler=self._send),
            ToolSpec("mark_read", Permission.MODIFY, "Mark a message read.",
                     required=("uid",), handler=self._mark_read),
        ]

    def _login(self, ctx: ToolContext):
        c = ctx.credentials
        host = check_public_host(str(c.get("imap_host", "")))
        conn = self._imap(host, int(c.get("imap_port", 993)))
        try:
            conn.login(str(c["username"]), str(c["password"]))
            conn.select("INBOX")
        except imaplib.IMAP4.error as exc:
            raise ProviderError("IMAP login failed") from exc
        return conn

    def _list(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        n = max(1, min(int(a.get("max_results", 20)), 100))
        conn = self._login(ctx)
        try:
            _, data = conn.uid("search", None, "UNSEEN")
            return [u.decode() for u in (data[0].split() if data and data[0] else [])][-n:]
        finally:
            conn.logout()

    def _get(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        uid = need(a, "uid")
        if not _UID.match(uid):
            raise InvalidRequest("invalid uid")
        conn = self._login(ctx)
        try:
            _, data = conn.uid("fetch", uid, "(BODY.PEEK[])")
            raw = next((p[1] for p in data if isinstance(p, tuple)), b"")
        finally:
            conn.logout()
        msg = email.message_from_bytes(raw, policy=policy.default)
        body_part = msg.get_body(preferencelist=("plain", "html"))
        return {"uid": uid, "from": str(msg.get("From", "")), "to": str(msg.get("To", "")),
                "subject": str(msg.get("Subject", "")), "message_id": str(msg.get("Message-ID", "")),
                "references": str(msg.get("References", "")), "headers": {k.lower(): str(v) for k, v in msg.items()},
                "body": body_part.get_content()[:20000] if body_part else ""}

    def _send(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        c = ctx.credentials
        msg = build_mime(need(a, "to"), need(a, "subject"), need(a, "body"),
                         str(a.get("in_reply_to", "")), str(a.get("references", "")), sender=str(c["username"]))
        smtp = self._smtp(check_public_host(str(c.get("smtp_host", ""))), int(c.get("smtp_port", 587)))
        try:
            smtp.login(str(c["username"]), str(c["password"]))
            smtp.send_message(msg)
        except smtplib.SMTPException as exc:
            raise ProviderError("SMTP send failed") from exc
        finally:
            try:
                smtp.quit()
            except Exception:  # noqa: BLE001
                pass
        return {"sent": True}

    def _mark_read(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        uid = need(a, "uid")
        if not _UID.match(uid):
            raise InvalidRequest("invalid uid")
        conn = self._login(ctx)
        try:
            conn.uid("store", uid, "+FLAGS", "(\\Seen)")
        finally:
            conn.logout()
        return {"ok": True}
