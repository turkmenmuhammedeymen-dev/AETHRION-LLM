"""Official Gmail REST adapter for AETHRION CONNECT."""
from __future__ import annotations

import base64
from email.message import EmailMessage
from email.utils import parseaddr
import re
import time
from typing import Any, Mapping
from urllib.parse import quote

from aethrion.connect.contracts import (
    ConnectorError, ConnectorPrincipal, ConnectorCredentialMissing, Operation,
)
from aethrion.connect.oauth import OAuthManager, OAuthError
from aethrion.connect.store import ConnectStore


_GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


class GmailAdapter:
    """Allowlisted Gmail operations. Incoming message content is always untrusted."""

    provider_id = "gmail"

    _ACTIONS = {
        "list_messages": Operation.READ,
        "get_thread": Operation.READ,
        "reply_to_thread": Operation.SEND,
        "send_message": Operation.SEND,
        "create_draft": Operation.DRAFT,
        "modify_labels": Operation.MODIFY,
        "trash_message": Operation.DELETE,
    }

    def __init__(self, store: ConnectStore, oauth: OAuthManager, *, http_client: Any = None):
        self.store = store
        self.oauth = oauth
        self.http_client = http_client

    def _get_credential(self, user_id: str) -> dict[str, Any]:
        credential = self.store.get_credential(user_id, self.provider_id, "oauth")
        if not credential or not credential.get("access_token"):
            raise ConnectorCredentialMissing("Gmail account is not connected.")
        expires_at = credential.get("expires_at")
        if (
            isinstance(expires_at, (int, float))
            and not isinstance(expires_at, bool)
            and expires_at <= time.time() + 60
        ):
            try:
                self.oauth.refresh(ConnectorPrincipal(user_id), self.provider_id)
            except OAuthError as exc:
                raise ConnectorError("Gmail access token refresh failed; reconnect the account.") from exc
            credential = self.store.get_credential(user_id, self.provider_id, "oauth")
            if not credential or not credential.get("access_token"):
                raise ConnectorCredentialMissing("Gmail account is not connected after refresh.")
        return credential

    def _request(
        self, user_id: str, method: str, path: str, *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        credential = self._get_credential(user_id)
        url = _GMAIL_API + path
        for attempt in range(2):
            headers = {"Authorization": "Bearer " + credential["access_token"]}
            if self.http_client is not None:
                response = self.http_client.request(
                    method, url, headers=headers, params=params, json=json_body, timeout=20
                )
            else:
                import httpx
                with httpx.Client(timeout=20) as client:
                    response = client.request(
                        method, url, headers=headers, params=params, json=json_body
                    )
            status = getattr(response, "status_code", 0)
            if status == 401 and attempt == 0:
                try:
                    self.oauth.refresh(ConnectorPrincipal(user_id), self.provider_id)
                except OAuthError as exc:
                    raise ConnectorError("Gmail rejected the access token and refresh failed.") from exc
                credential = self.store.get_credential(user_id, self.provider_id, "oauth") or {}
                if not credential.get("access_token"):
                    raise ConnectorCredentialMissing("Gmail access token is unavailable after refresh.")
                continue
            if status < 200 or status >= 300:
                raise ConnectorError(f"Gmail API request failed with HTTP {status}.")
            if status == 204:
                return {}
            try:
                data = response.json()
            except Exception as exc:
                raise ConnectorError("Gmail API returned invalid JSON.") from exc
            if not isinstance(data, dict):
                raise ConnectorError("Gmail API returned an invalid response object.")
            return data
        raise ConnectorError("Gmail API authorization retry was exhausted.")

    @staticmethod
    def _id(value: Any, field: str) -> str:
        if not isinstance(value, str) or not _ID_RE.fullmatch(value):
            raise ConnectorError(f"Invalid Gmail {field}.")
        return value

    @staticmethod
    def _decode_body(payload: Mapping[str, Any], *, budget: int = 3000) -> tuple[str, bool, bool]:
        chunks: list[str] = []
        has_attachments = False
        body_truncated = False

        def visit(part: Mapping[str, Any]) -> None:
            nonlocal has_attachments, body_truncated
            filename = part.get("filename")
            if isinstance(filename, str) and filename:
                has_attachments = True
            body = part.get("body")
            mime = str(part.get("mimeType", "")).lower()
            if isinstance(body, Mapping) and isinstance(body.get("data"), str) and mime == "text/plain":
                if len(body["data"]) > 40_000:
                    body_truncated = True
                    return
                try:
                    raw = base64.urlsafe_b64decode(body["data"] + "=" * (-len(body["data"]) % 4))
                    text = raw.decode("utf-8", errors="replace")
                    if text:
                        chunks.append(text)
                except Exception:
                    pass
            children = part.get("parts")
            if isinstance(children, list):
                for child in children[:30]:
                    if isinstance(child, Mapping):
                        visit(child)

        visit(payload)
        body_text = "\n".join(chunks).strip()
        return body_text[:budget], has_attachments, body_truncated

    def _thread(self, user_id: str, thread_id: str) -> dict[str, Any]:
        thread_id = self._id(thread_id, "thread ID")
        data = self._request(user_id, "GET", f"/threads/{quote(thread_id, safe='')}", params={"format": "full"})
        messages = data.get("messages")
        if not isinstance(messages, list):
            raise ConnectorError("Gmail thread response did not contain messages.")
        parsed = []
        for message in messages[-10:]:
            if not isinstance(message, Mapping):
                continue
            payload = message.get("payload") or {}
            headers = {}
            raw_headers = payload.get("headers", []) if isinstance(payload, Mapping) else []
            if isinstance(raw_headers, list):
                for header in raw_headers[:100]:
                    if isinstance(header, Mapping) and isinstance(header.get("name"), str):
                        headers[header["name"].lower()] = str(header.get("value", ""))[:2000]
            body_text, has_attachments, body_truncated = self._decode_body(payload if isinstance(payload, Mapping) else {})
            parsed.append({
                "message_id": str(message.get("id", ""))[:200],
                "thread_id": thread_id,
                "from_address": headers.get("from", "")[:1000],
                "to_address": headers.get("to", "")[:1000],
                "subject": headers.get("subject", "")[:1000],
                "date": headers.get("date", "")[:200],
                "rfc_message_id": headers.get("message-id", "")[:500],
                "in_reply_to": headers.get("in-reply-to", "")[:500],
                "references": headers.get("references", "")[:2000],
                "headers": {
                    key: headers[key] for key in (
                        "auto-submitted", "precedence", "list-id", "x-auto-response-suppress"
                    ) if key in headers
                },
                "body_text": body_text,
                "has_attachments": has_attachments,
                "body_truncated": body_truncated,
            })
        return {"thread_id": thread_id, "messages": parsed, "truncated": len(messages) > len(parsed)}

    @staticmethod
    def _mime_message(to_address: str, subject: str, body_text: str, *,
                      in_reply_to: str | None = None, references: str | None = None) -> str:
        parsed_to = parseaddr(to_address)[1]
        if not parsed_to or "@" not in parsed_to or "\r" in to_address or "\n" in to_address:
            raise ConnectorError("A single valid recipient address is required.")
        if not isinstance(subject, str) or not subject.strip() or len(subject) > 1000 or "\r" in subject or "\n" in subject:
            raise ConnectorError("Subject must be a non-empty single line.")
        if not isinstance(body_text, str) or not body_text.strip() or len(body_text) > 20_000:
            raise ConnectorError("Email body must be non-empty and no longer than 20000 characters.")
        message = EmailMessage()
        message["To"] = parsed_to
        message["Subject"] = subject
        if in_reply_to:
            if "\r" in in_reply_to or "\n" in in_reply_to or len(in_reply_to) > 500:
                raise ConnectorError("Invalid In-Reply-To header.")
            message["In-Reply-To"] = in_reply_to
        if references:
            if "\r" in references or "\n" in references or len(references) > 2000:
                raise ConnectorError("Invalid References header.")
            message["References"] = references
        message.set_content(body_text)
        return base64.urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("=")

    def execute(
        self, *, operation: Operation, action: str, payload: dict[str, Any],
        credential: dict[str, Any], user_id: str,
    ) -> dict[str, Any]:
        expected = self._ACTIONS.get(action)
        if expected is None or expected != operation:
            raise ConnectorError("Gmail action is not allowed for the requested operation.")
        if not isinstance(payload, dict):
            raise ConnectorError("Gmail payload must be an object.")

        if action == "list_messages":
            query = payload.get("query", "")
            limit = payload.get("max_results", 20)
            if not isinstance(query, str) or len(query) > 500 or any(ord(ch) < 32 for ch in query):
                raise ConnectorError("Invalid Gmail search query.")
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
                raise ConnectorError("max_results must be between 1 and 100.")
            data = self._request(user_id, "GET", "/messages", params={"q": query, "maxResults": limit})
            messages = data.get("messages", [])
            if not isinstance(messages, list):
                raise ConnectorError("Gmail message list is invalid.")
            return {
                "messages": [
                    {"message_id": str(item.get("id", ""))[:200], "thread_id": str(item.get("threadId", ""))[:200]}
                    for item in messages[:limit] if isinstance(item, Mapping)
                ],
                "result_size_estimate": int(data.get("resultSizeEstimate", 0) or 0),
            }

        if action == "get_thread":
            thread_id = self._id(payload.get("thread_id"), "thread ID")
            return self._thread(user_id, thread_id)

        if action in {"reply_to_thread", "send_message", "create_draft"}:
            to_address = payload.get("to")
            subject = payload.get("subject")
            body_text = payload.get("body_text")
            thread_id = payload.get("thread_id")
            in_reply_to = None
            references = None
            if action == "reply_to_thread":
                thread_id = self._id(thread_id, "thread ID")
                target_message_id = self._id(payload.get("in_reply_to"), "message ID")
                thread = self._thread(user_id, thread_id)
                parent = next((m for m in thread["messages"] if m["message_id"] == target_message_id), None)
                if parent is None or not parent.get("rfc_message_id"):
                    raise ConnectorError("Reply target is not present in the specified thread.")
                in_reply_to = parent["rfc_message_id"]
                prior_refs = parent.get("references", "").strip()
                references = (prior_refs + " " + in_reply_to).strip() if prior_refs else in_reply_to
            raw = self._mime_message(to_address, subject, body_text, in_reply_to=in_reply_to, references=references)
            if action == "create_draft":
                message: dict[str, Any] = {"raw": raw}
                if thread_id:
                    message["threadId"] = self._id(thread_id, "thread ID")
                data = self._request(user_id, "POST", "/drafts", json_body={"message": message})
                return {"draft_id": str(data.get("id", ""))[:200], "message_id": str(data.get("message", {}).get("id", ""))[:200]}
            send_body: dict[str, Any] = {"raw": raw}
            if action == "reply_to_thread":
                send_body["threadId"] = thread_id
            data = self._request(user_id, "POST", "/messages/send", json_body=send_body)
            return {"message_id": str(data.get("id", ""))[:200], "thread_id": str(data.get("threadId", ""))[:200]}

        if action == "modify_labels":
            message_id = self._id(payload.get("message_id"), "message ID")
            add = payload.get("add_label_ids", [])
            remove = payload.get("remove_label_ids", [])
            for collection in (add, remove):
                if not isinstance(collection, list) or len(collection) > 50 or any(
                    not isinstance(value, str) or not _LABEL_RE.fullmatch(value) for value in collection
                ):
                    raise ConnectorError("Label IDs must be bounded Gmail label identifiers.")
            return self._request(
                user_id, "POST", f"/messages/{quote(message_id, safe='')}/modify",
                json_body={"addLabelIds": add, "removeLabelIds": remove},
            )

        if action == "trash_message":
            message_id = self._id(payload.get("message_id"), "message ID")
            data = self._request(user_id, "POST", f"/messages/{quote(message_id, safe='')}/trash")
            return {"message_id": str(data.get("id", message_id))[:200], "trashed": True}

        raise ConnectorError("Unsupported Gmail action.")
