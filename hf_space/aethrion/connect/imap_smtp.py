"""Generic IMAP/SMTP adapter with TLS, public-address pinning and strict actions."""
from __future__ import annotations

from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
import imaplib
import ipaddress
import re
import smtplib
import socket
import ssl
from typing import Any

from .contracts import ConnectorError, Operation


_HOST = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$")
_EMAIL = re.compile(r"^[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+$")


class IMAPSMTPAdapter:
    """IMAP/SMTP access. User credentials are read only from CONNECT's encrypted vault."""

    provider_id = "imap_smtp"

    _ACTIONS = {
        "verify_connection": Operation.READ,
        "list_messages": Operation.READ,
        "get_message": Operation.READ,
        "create_draft": Operation.DRAFT,
        "send_message": Operation.SEND,
        "mark_read": Operation.MODIFY,
        "delete_message": Operation.DELETE,
    }

    def __init__(self, *, resolver=None):
        self.resolver = resolver or socket.getaddrinfo

    @staticmethod
    def _host(value: Any, field: str) -> str:
        if not isinstance(value, str) or not _HOST.fullmatch(value) or ".." in value:
            raise ConnectorError(f"Invalid {field} hostname.")
        try:
            normalized = value.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise ConnectorError(f"Invalid {field} hostname.") from exc
        try:
            ipaddress.ip_address(normalized)
        except ValueError:
            return normalized
        raise ConnectorError(f"{field} must be a DNS hostname, not an IP literal.")

    def _public_ip(self, host: str, port: int) -> str:
        try:
            results = self.resolver(host, port, type=socket.SOCK_STREAM)
            addresses = {item[4][0] for item in results}
            if not addresses:
                raise ValueError("no addresses")
            parsed = [ipaddress.ip_address(address) for address in addresses]
            if any(not address.is_global for address in parsed):
                raise ConnectorError("Private, loopback, link-local and reserved mail hosts are blocked.")
            return sorted(addresses)[0]
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError("Mail host DNS resolution failed.") from exc

    @staticmethod
    def _config(credential: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(credential, dict):
            raise ConnectorError("IMAP/SMTP credentials are invalid.")
        username = credential.get("username")
        password = credential.get("password")
        if not isinstance(username, str) or not username.strip() or len(username) > 320:
            raise ConnectorError("Mail username is invalid.")
        if not isinstance(password, str) or not password or len(password) > 2048:
            raise ConnectorError("Mail app password is invalid.")
        imap_host = IMAPSMTPAdapter._host(credential.get("imap_host"), "IMAP")
        smtp_host = IMAPSMTPAdapter._host(credential.get("smtp_host"), "SMTP")
        imap_port = credential.get("imap_port", 993)
        smtp_port = credential.get("smtp_port", 465)
        if type(imap_port) is not int or imap_port != 993:
            raise ConnectorError("IMAP must use port 993 with implicit TLS.")
        if type(smtp_port) is not int or smtp_port not in {465, 587}:
            raise ConnectorError("SMTP must use port 465 (implicit TLS) or 587 (STARTTLS).")
        return {
            "username": username.strip(), "password": password,
            "imap_host": imap_host, "imap_port": imap_port,
            "smtp_host": smtp_host, "smtp_port": smtp_port,
        }

    def _imap(self, config):
        host, port = config["imap_host"], config["imap_port"]
        address = self._public_ip(host, port)
        context = ssl.create_default_context()

        class PinnedIMAP4SSL(imaplib.IMAP4_SSL):
            def _create_socket(inner_self, timeout):
                raw = socket.create_connection((address, port), timeout=timeout)
                return context.wrap_socket(raw, server_hostname=host)

        client = PinnedIMAP4SSL(host, port, ssl_context=context, timeout=15)
        try:
            client.login(config["username"], config["password"])
        except Exception:
            try:
                client.logout()
            except Exception:
                pass
            raise ConnectorError("IMAP authentication failed.")
        return client

    def _smtp(self, config):
        host, port = config["smtp_host"], config["smtp_port"]
        address = self._public_ip(host, port)
        context = ssl.create_default_context()
        if port == 465:
            class PinnedSMTPSSL(smtplib.SMTP_SSL):
                def _get_socket(inner_self, ignored_host, ignored_port, timeout):
                    raw = socket.create_connection((address, port), timeout=timeout)
                    return context.wrap_socket(raw, server_hostname=host)
            client = PinnedSMTPSSL(timeout=15, context=context)
            client.connect(host, port)
        else:
            class PinnedSMTP(smtplib.SMTP):
                def _get_socket(inner_self, ignored_host, ignored_port, timeout):
                    return socket.create_connection((address, port), timeout=timeout)
            client = PinnedSMTP(timeout=15)
            client.connect(host, port)
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
        try:
            client.login(config["username"], config["password"])
        except Exception:
            try:
                client.quit()
            except Exception:
                pass
            raise ConnectorError("SMTP authentication failed.")
        return client

    @staticmethod
    def _mailbox(value: Any) -> str:
        if value is None:
            return "INBOX"
        if not isinstance(value, str) or value not in {"INBOX", "Drafts"}:
            raise ConnectorError("Only INBOX and Drafts mailboxes are supported.")
        return value

    @staticmethod
    def _uid(value: Any) -> str:
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if not isinstance(value, str) or not value.isdigit() or len(value) > 20:
            raise ConnectorError("Invalid IMAP message UID.")
        return value

    @staticmethod
    def _parse_message(raw: bytes, uid: str) -> dict[str, Any]:
        msg = message_from_bytes(raw, policy=policy.default)
        body = ""
        has_attachments = False
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_disposition() == "attachment":
                    has_attachments = True
                if part.get_content_type() == "text/plain" and part.get_content_disposition() != "attachment":
                    try:
                        body += str(part.get_content())[:20_000]
                    except Exception:
                        continue
        else:
            try:
                body = str(msg.get_content())[:20_000]
            except Exception:
                body = ""
        return {
            "message_id": uid,
            "from_address": str(msg.get("From", ""))[:1000],
            "to_address": str(msg.get("To", ""))[:1000],
            "subject": str(msg.get("Subject", ""))[:1000],
            "date": str(msg.get("Date", ""))[:200],
            "body_text": body[:20_000],
            "has_attachments": has_attachments,
        }

    def execute(self, *, operation: Operation, action: str, payload: dict[str, Any],
                credential: dict[str, Any], user_id: str) -> dict[str, Any]:
        expected = self._ACTIONS.get(action)
        if expected is None or expected is not operation:
            raise ConnectorError("IMAP/SMTP action is not allowed for the requested operation.")
        config = self._config(credential)
        if action == "verify_connection":
            imap = self._imap(config)
            try:
                status, _ = imap.select("INBOX", readonly=True)
                if status != "OK":
                    raise ConnectorError("IMAP mailbox verification failed.")
            finally:
                try:
                    imap.logout()
                except Exception:
                    pass
            smtp = self._smtp(config)
            try:
                smtp.noop()
            finally:
                try:
                    smtp.quit()
                except Exception:
                    pass
            return {"connected": True, "imap_tls": True, "smtp_tls": True}

        if action in {"list_messages", "get_message", "create_draft", "mark_read", "delete_message"}:
            imap = self._imap(config)
            try:
                mailbox = self._mailbox(payload.get("mailbox"))
                status, _ = imap.select(mailbox, readonly=action in {"list_messages", "get_message"})
                if status != "OK":
                    raise ConnectorError("IMAP mailbox could not be selected.")
                if action == "list_messages":
                    search = payload.get("search", "UNSEEN")
                    if search not in {"ALL", "UNSEEN", "SEEN"}:
                        raise ConnectorError("IMAP search must be ALL, UNSEEN or SEEN.")
                    status, data = imap.uid("search", None, search)
                    if status != "OK":
                        raise ConnectorError("IMAP search failed.")
                    limit = payload.get("limit", 20)
                    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
                        raise ConnectorError("IMAP message limit must be between 1 and 50.")
                    uids = (data[0] or b"").split()[-limit:]
                    return {"messages": [{"message_id": uid.decode("ascii")} for uid in uids]}
                if action == "get_message":
                    uid = self._uid(payload.get("message_id"))
                    status, data = imap.uid("fetch", uid, "(RFC822)")
                    if status != "OK" or not data or not isinstance(data[0], tuple):
                        raise ConnectorError("IMAP message could not be fetched.")
                    return self._parse_message(data[0][1][:64_000], uid)
                if action == "create_draft":
                    to = payload.get("to")
                    subject = payload.get("subject")
                    body = payload.get("body_text")
                    address = parseaddr(to)[1] if isinstance(to, str) else ""
                    if not _EMAIL.fullmatch(address) or "\\r" in str(to) or "\\n" in str(to):
                        raise ConnectorError("A valid single recipient is required.")
                    if not isinstance(subject, str) or not subject.strip() or len(subject) > 998 or "\\r" in subject or "\\n" in subject:
                        raise ConnectorError("Subject must be a single line.")
                    if not isinstance(body, str) or not body.strip() or len(body) > 20_000:
                        raise ConnectorError("Draft body is invalid.")
                    message = EmailMessage()
                    message["To"] = address
                    message["Subject"] = subject
                    message.set_content(body)
                    status, _ = imap.append("Drafts", "\\Draft", None, message.as_bytes())
                    if status != "OK":
                        raise ConnectorError("IMAP draft could not be saved.")
                    return {"draft_saved": True}
                uid = self._uid(payload.get("message_id"))
                if action == "mark_read":
                    read = payload.get("read", True)
                    if type(read) is not bool:
                        raise ConnectorError("read must be a boolean.")
                    mode = "+FLAGS" if read else "-FLAGS"
                    status, _ = imap.uid("store", uid, mode, "\\Seen")
                    if status != "OK":
                        raise ConnectorError("IMAP message flag update failed.")
                    return {"message_id": uid, "updated": True}
                status, _ = imap.uid("store", uid, "+FLAGS", "\\Deleted")
                if status != "OK":
                    raise ConnectorError("IMAP delete flag update failed.")
                try:
                    status, _ = imap.uid("expunge", uid)
                    deleted = status == "OK"
                except Exception:
                    deleted = False
                return {"message_id": uid, "deleted": deleted, "delete_marked": True}
            finally:
                try:
                    imap.logout()
                except Exception:
                    pass

        if action == "send_message":
            to = payload.get("to")
            subject = payload.get("subject")
            body = payload.get("body_text")
            address = parseaddr(to)[1] if isinstance(to, str) else ""
            if not _EMAIL.fullmatch(address) or "\\r" in str(to) or "\\n" in str(to):
                raise ConnectorError("A valid single recipient is required.")
            if not isinstance(subject, str) or not subject.strip() or len(subject) > 998 or "\\r" in subject or "\\n" in subject:
                raise ConnectorError("Subject must be a single line.")
            if not isinstance(body, str) or not body.strip() or len(body) > 20_000:
                raise ConnectorError("Email body is invalid.")
            message = EmailMessage()
            message["From"] = config["username"]
            message["To"] = address
            message["Subject"] = subject
            message.set_content(body)
            smtp = self._smtp(config)
            try:
                smtp.send_message(message)
            except Exception as exc:
                raise ConnectorError("SMTP message delivery failed.") from exc
            finally:
                try:
                    smtp.quit()
                except Exception:
                    pass
            return {"sent": True, "recipient": address}
        raise ConnectorError("Unsupported IMAP/SMTP action.")
