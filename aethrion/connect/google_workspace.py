"""First-party adapters for Google Workspace and Microsoft Graph.

Only fixed provider endpoints and explicit actions are supported. Provider content is
returned as untrusted data; credentials and authorization headers are never returned.
"""
from __future__ import annotations

import base64
from email.message import EmailMessage
from email.utils import parseaddr
import json
import re
import secrets
from typing import Any, Mapping
from urllib.parse import quote

from .contracts import ConnectorCredentialExpired, ConnectorError, Operation


_ID = re.compile(r"^[A-Za-z0-9_=-]{1,512}$")
_EMAIL = re.compile(r"^[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+$")


def _text(value: Any, name: str, *, maximum: int = 20_000, required: bool = True) -> str:
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise ConnectorError(f"Invalid {name}.")
    return value


def _identifier(value: Any, name: str) -> str:
    value = _text(value, name, maximum=512)
    if not _ID.fullmatch(value):
        raise ConnectorError(f"Invalid {name}.")
    return value


def _address(value: Any, name: str) -> str:
    value = _text(value, name, maximum=320)
    address = parseaddr(value)[1]
    if not _EMAIL.fullmatch(address) or "\r" in value or "\n" in value:
        raise ConnectorError(f"Invalid {name}.")
    return address


def _expect(operation: Operation, expected: Operation, action: str) -> None:
    if operation is not expected:
        raise ConnectorError(f"Action {action} requires the {expected.value} operation.")


class _ProviderHTTP:
    def __init__(self, client: Any = None):
        self.client = client

    def request(self, method: str, url: str, *, token: str, params=None, json_body=None, content=None, headers=None):
        request_headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if headers:
            request_headers.update(headers)
        try:
            if self.client is not None:
                response = self.client.request(
                    method, url, params=params, json=json_body, content=content,
                    headers=request_headers, timeout=20,
                )
            else:
                import httpx
                with httpx.Client(timeout=20, follow_redirects=False) as client:
                    response = client.request(
                        method, url, params=params, json=json_body, content=content,
                        headers=request_headers,
                    )
        except Exception as exc:
            raise ConnectorError("Provider network request failed.") from exc
        if response.status_code == 401:
            raise ConnectorCredentialExpired("Provider access token expired or was rejected.")
        if not 200 <= response.status_code < 300:
            raise ConnectorError(f"Provider request failed with HTTP {response.status_code}.")
        if response.status_code == 204 or not response.content:
            return {}
        try:
            value = response.json()
        except Exception:
            value = {
                "content_base64": base64.b64encode(response.content[:32_000]).decode("ascii"),
                "content_truncated": len(response.content) > 32_000,
            }
        if not isinstance(value, dict):
            raise ConnectorError("Provider returned an unexpected response shape.")
        return value


class GoogleWorkspaceAdapter:
    """Gmail, Calendar and Drive REST adapters using official Google endpoints."""

    provider_ids = frozenset({"google_calendar", "google_drive"})

    def __init__(self, provider_id: str, client: Any = None):
        if provider_id not in self.provider_ids:
            raise ValueError("Unsupported Google Workspace provider.")
        self.provider_id = provider_id
        self.http = _ProviderHTTP(client)

    def execute(self, *, operation: Operation, action: str, payload: dict[str, Any],
                credential: dict[str, Any], user_id: str) -> dict[str, Any]:
        token = _text(credential.get("access_token"), "Google access token", maximum=16_384)
        if self.provider_id == "google_calendar" and action in {
            "list_events", "create_event", "update_event", "delete_event",
        }:
            return self._calendar(operation, action, payload, token)
        if self.provider_id == "google_drive" and action in {
            "list_files", "get_file", "create_folder", "update_file_metadata",
            "upload_file", "download_file", "delete_file",
        }:
            return self._drive(operation, action, payload, token)
        raise ConnectorError(f"Unsupported Google Workspace action: {action}")

    def _gmail(self, operation, action, payload, token):
        base = "https://gmail.googleapis.com/gmail/v1/users/me"
        if action == "list_messages":
            _expect(operation, Operation.READ, action)
            params = {"maxResults": min(max(int(payload.get("limit", 20)), 1), 100)}
            if "query" in payload:
                params["q"] = _text(payload["query"], "Gmail query", maximum=1000)
            return self.http.request("GET", base + "/messages", token=token, params=params)
        if action == "get_message":
            _expect(operation, Operation.READ, action)
            mid = quote(_identifier(payload.get("message_id"), "message_id"), safe="")
            return self.http.request("GET", base + f"/messages/{mid}", token=token,
                                     params={"format": "full"})
        if action in {"create_draft", "send_message", "reply_to_thread"}:
            expected = Operation.DRAFT if action == "create_draft" else Operation.SEND
            _expect(operation, expected, action)
            raw = self._gmail_raw(payload, reply=action == "reply_to_thread")
            if action == "create_draft":
                body = {"message": {"raw": raw}}
                if payload.get("thread_id"):
                    body["message"]["threadId"] = _identifier(payload["thread_id"], "thread_id")
                return self.http.request("POST", base + "/drafts", token=token, json_body=body)
            body = {"raw": raw}
            if action == "reply_to_thread":
                body["threadId"] = _identifier(payload.get("thread_id"), "thread_id")
            return self.http.request("POST", base + "/messages/send", token=token, json_body=body)
        if action == "modify_labels":
            _expect(operation, Operation.MODIFY, action)
            mid = quote(_identifier(payload.get("message_id"), "message_id"), safe="")
            add = payload.get("add_label_ids", [])
            remove = payload.get("remove_label_ids", [])
            if not isinstance(add, list) or not isinstance(remove, list) or len(add) + len(remove) > 50:
                raise ConnectorError("Invalid Gmail label update.")
            return self.http.request("POST", base + f"/messages/{mid}/modify", token=token,
                                     json_body={"addLabelIds": add, "removeLabelIds": remove})
        if action == "delete_message":
            _expect(operation, Operation.DELETE, action)
            mid = quote(_identifier(payload.get("message_id"), "message_id"), safe="")
            return self.http.request("DELETE", base + f"/messages/{mid}", token=token)
        raise ConnectorError("Unsupported Gmail action.")

    @staticmethod
    def _gmail_raw(payload: Mapping[str, Any], *, reply: bool) -> str:
        to = _address(payload.get("to"), "recipient")
        subject = _text(payload.get("subject"), "subject", maximum=998)
        if "\r" in subject or "\n" in subject:
            raise ConnectorError("Email subject cannot contain line breaks.")
        body = _text(payload.get("body_text"), "email body", maximum=20_000)
        msg = EmailMessage()
        msg["To"] = to
        msg["Subject"] = subject
        if reply:
            msg_id = _text(payload.get("in_reply_to"), "in_reply_to", maximum=998)
            if "\r" in msg_id or "\n" in msg_id:
                raise ConnectorError("Invalid reply reference.")
            msg["In-Reply-To"] = msg_id
            msg["References"] = msg_id
        msg.set_content(body)
        return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii").rstrip("=")

    def _calendar(self, operation, action, payload, token):
        base = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
        if action == "list_events":
            _expect(operation, Operation.READ, action)
            params = {"maxResults": min(max(int(payload.get("limit", 20)), 1), 100)}
            for key in ("timeMin", "timeMax", "q", "pageToken"):
                if key in payload:
                    params[key] = _text(payload[key], key, maximum=1000)
            return self.http.request("GET", base, token=token, params=params)
        if action == "create_event":
            _expect(operation, Operation.MODIFY, action)
            body = self._calendar_event(payload)
            return self.http.request("POST", base, token=token, json_body=body)
        event_id = quote(_identifier(payload.get("event_id"), "event_id"), safe="")
        if action == "update_event":
            _expect(operation, Operation.MODIFY, action)
            body = self._calendar_event(payload, partial=True)
            return self.http.request("PATCH", base + f"/{event_id}", token=token, json_body=body)
        if action == "delete_event":
            _expect(operation, Operation.DELETE, action)
            return self.http.request("DELETE", base + f"/{event_id}", token=token)
        raise ConnectorError("Unsupported Calendar action.")

    @staticmethod
    def _calendar_event(payload, *, partial=False):
        allowed = {"summary", "description", "location", "start", "end", "attendees", "reminders"}
        if set(payload) - allowed - ({"event_id"} if partial else set()):
            raise ConnectorError("Calendar event contains unsupported fields.")
        body = {}
        for key in allowed:
            if key not in payload:
                continue
            value = payload[key]
            if key in {"summary", "description", "location"}:
                body[key] = _text(value, key, maximum=8000, required=False)
            elif key in {"start", "end"}:
                if not isinstance(value, dict) or not ({"dateTime", "date"} & set(value)):
                    raise ConnectorError(f"Calendar {key} requires date or dateTime.")
                body[key] = value
            elif key == "attendees":
                if not isinstance(value, list) or len(value) > 50:
                    raise ConnectorError("Invalid Calendar attendees.")
                if any(not isinstance(item, dict) for item in value):
                    raise ConnectorError("Each Calendar attendee must be an object.")
                body[key] = [{"email": _address(item.get("email"), "attendee")} for item in value]
            elif key == "reminders":
                if not isinstance(value, dict) or set(value) - {"useDefault", "overrides"}:
                    raise ConnectorError("Invalid Calendar reminders.")
                body[key] = value
        if not partial and not {"summary", "start", "end"}.issubset(body):
            raise ConnectorError("Calendar event requires summary, start and end.")
        return body

    def _drive(self, operation, action, payload, token):
        base = "https://www.googleapis.com/drive/v3/files"
        if action == "list_files":
            _expect(operation, Operation.READ, action)
            params = {
                "pageSize": min(max(int(payload.get("limit", 20)), 1), 100),
                "fields": "files(id,name,mimeType,modifiedTime,webViewLink),nextPageToken",
            }
            if "query" in payload:
                params["q"] = _text(payload["query"], "Drive query", maximum=1000)
            if "page_token" in payload:
                params["pageToken"] = _text(payload["page_token"], "page_token", maximum=1000)
            return self.http.request("GET", base, token=token, params=params)
        if action == "get_file":
            _expect(operation, Operation.READ, action)
            fid = quote(_identifier(payload.get("file_id"), "file_id"), safe="")
            return self.http.request("GET", base + f"/{fid}", token=token,
                                     params={"fields": "id,name,mimeType,size,modifiedTime,webViewLink"})
        if action == "create_folder":
            _expect(operation, Operation.MODIFY, action)
            name = _text(payload.get("name"), "folder name", maximum=255)
            return self.http.request("POST", base, token=token,
                                     json_body={"name": name, "mimeType": "application/vnd.google-apps.folder"})
        if action == "update_file_metadata":
            _expect(operation, Operation.MODIFY, action)
            fid = quote(_identifier(payload.get("file_id"), "file_id"), safe="")
            body = {}
            if "name" in payload:
                body["name"] = _text(payload["name"], "file name", maximum=255)
            if not body:
                raise ConnectorError("No supported Drive metadata changes were supplied.")
            return self.http.request("PATCH", base + f"/{fid}", token=token, json_body=body)
        if action == "upload_file":
            _expect(operation, Operation.MODIFY, action)
            name = _text(payload.get("name"), "file name", maximum=255)
            mime_type = _text(payload.get("mime_type", "text/plain"), "MIME type", maximum=120)
            if not re.fullmatch(r"[A-Za-z0-9.+-]+/[A-Za-z0-9.+-]+", mime_type):
                raise ConnectorError("Invalid file MIME type.")
            encoded = _text(payload.get("content_base64"), "file content", maximum=44_000)
            try:
                content_bytes = base64.b64decode(encoded, validate=True)
            except Exception as exc:
                raise ConnectorError("File content must be valid base64.") from exc
            if not content_bytes or len(content_bytes) > 32_000:
                raise ConnectorError("Drive uploads are limited to 32 KB per request.")
            metadata = {"name": name}
            if payload.get("parent_id"):
                metadata["parents"] = [_identifier(payload["parent_id"], "parent_id")]
            boundary = "aethrion_connect_" + base64.urlsafe_b64encode(
                secrets.token_bytes(12)
            ).decode("ascii").rstrip("=")
            body = (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                + json.dumps(metadata, ensure_ascii=False)
                + f"\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n"
            ).encode("utf-8") + content_bytes + f"\r\n--{boundary}--".encode("ascii")
            return self.http.request(
                "POST", "https://www.googleapis.com/upload/drive/v3/files",
                token=token, params={"uploadType": "multipart"},
                content=body, headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            )
        if action == "download_file":
            _expect(operation, Operation.READ, action)
            fid = quote(_identifier(payload.get("file_id"), "file_id"), safe="")
            return self.http.request("GET", base + f"/{fid}", token=token, params={"alt": "media"})
        if action == "delete_file":
            _expect(operation, Operation.DELETE, action)
            fid = quote(_identifier(payload.get("file_id"), "file_id"), safe="")
            return self.http.request("DELETE", base + f"/{fid}", token=token)
        raise ConnectorError("Unsupported Drive action.")


class MicrosoftGraphAdapter:
    """Outlook mail operations through the official Microsoft Graph API."""

    provider_id = "outlook"

    def __init__(self, client: Any = None):
        self.http = _ProviderHTTP(client)
        self.base = "https://graph.microsoft.com/v1.0/me"

    def execute(self, *, operation: Operation, action: str, payload: dict[str, Any],
                credential: dict[str, Any], user_id: str) -> dict[str, Any]:
        token = _text(credential.get("access_token"), "Microsoft access token", maximum=16_384)
        if action == "list_messages":
            _expect(operation, Operation.READ, action)
            limit = min(max(int(payload.get("limit", 20)), 1), 100)
            params = {"$top": limit, "$select": "id,subject,from,toRecipients,receivedDateTime,bodyPreview,isRead,conversationId"}
            headers = None
            if "query" in payload:
                params["$search"] = '"' + _text(payload["query"], "Outlook search", maximum=500).replace('"', "") + '"'
                headers = {"ConsistencyLevel": "eventual"}
            return self.http.request("GET", self.base + "/messages", token=token,
                                     params=params, headers=headers)
        if action == "get_message":
            _expect(operation, Operation.READ, action)
            mid = quote(_identifier(payload.get("message_id"), "message_id"), safe="")
            return self.http.request("GET", self.base + f"/messages/{mid}", token=token)
        if action == "create_draft":
            _expect(operation, Operation.DRAFT, action)
            return self.http.request("POST", self.base + "/messages", token=token,
                                     json_body=self._message_body(payload))
        if action == "send_message":
            _expect(operation, Operation.SEND, action)
            return self.http.request("POST", self.base + "/sendMail", token=token,
                                     json_body={"message": self._message_body(payload), "saveToSentItems": True})
        if action == "reply_to_thread":
            _expect(operation, Operation.SEND, action)
            mid = quote(_identifier(payload.get("message_id"), "message_id"), safe="")
            body = {"comment": _text(payload.get("body_text"), "reply body", maximum=20_000)}
            return self.http.request("POST", self.base + f"/messages/{mid}/reply", token=token, json_body=body)
        if action == "modify_message":
            _expect(operation, Operation.MODIFY, action)
            mid = quote(_identifier(payload.get("message_id"), "message_id"), safe="")
            if set(payload) - {"message_id", "is_read", "categories"}:
                raise ConnectorError("Unsupported Outlook message modification.")
            body = {}
            if "is_read" in payload:
                if type(payload["is_read"]) is not bool:
                    raise ConnectorError("is_read must be a boolean.")
                body["isRead"] = payload["is_read"]
            if "categories" in payload:
                if not isinstance(payload["categories"], list) or len(payload["categories"]) > 20:
                    raise ConnectorError("Invalid Outlook categories.")
                body["categories"] = [_text(x, "category", maximum=100) for x in payload["categories"]]
            return self.http.request("PATCH", self.base + f"/messages/{mid}", token=token, json_body=body)
        if action == "delete_message":
            _expect(operation, Operation.DELETE, action)
            mid = quote(_identifier(payload.get("message_id"), "message_id"), safe="")
            return self.http.request("DELETE", self.base + f"/messages/{mid}", token=token)
        raise ConnectorError(f"Unsupported Outlook action: {action}")

    @staticmethod
    def _message_body(payload: Mapping[str, Any]) -> dict[str, Any]:
        recipient = _address(payload.get("to"), "recipient")
        subject = _text(payload.get("subject"), "subject", maximum=998)
        if "\r" in subject or "\n" in subject:
            raise ConnectorError("Email subject cannot contain line breaks.")
        body = _text(payload.get("body_text"), "email body", maximum=20_000)
        return {
            "subject": subject,
            "body": {"contentType": "Text", "content": body},
            "toRecipients": [{"emailAddress": {"address": recipient}}],
        }


class MicrosoftCalendarAdapter:
    """Outlook Calendar events through the official Microsoft Graph API."""

    provider_id = "outlook_calendar"
    _ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,7})?)?(Z|[+-]\d{2}:\d{2})?$")

    def __init__(self, client: Any = None):
        self.http = _ProviderHTTP(client)
        self.base = "https://graph.microsoft.com/v1.0/me/events"

    def execute(self, *, operation: Operation, action: str, payload: dict[str, Any],
                credential: dict[str, Any], user_id: str) -> dict[str, Any]:
        token = _text(credential.get("access_token"), "Microsoft access token", maximum=16_384)
        if action == "list_events":
            _expect(operation, Operation.READ, action)
            params: dict[str, Any] = {
                "$top": min(max(int(payload.get("limit", 20)), 1), 100),
                "$orderby": "start/dateTime",
                "$select": "id,subject,bodyPreview,start,end,location,attendees,isAllDay,webLink",
            }
            clauses = []
            if "timeMin" in payload:
                clauses.append("end/dateTime ge '" + self._iso(payload["timeMin"], "timeMin") + "'")
            if "timeMax" in payload:
                clauses.append("start/dateTime le '" + self._iso(payload["timeMax"], "timeMax") + "'")
            if clauses:
                params["$filter"] = " and ".join(clauses)
            return self.http.request("GET", self.base, token=token, params=params)
        if action == "create_event":
            _expect(operation, Operation.MODIFY, action)
            return self.http.request("POST", self.base, token=token, json_body=self._event(payload))
        eid = quote(_identifier(payload.get("event_id"), "event_id"), safe="")
        if action == "update_event":
            _expect(operation, Operation.MODIFY, action)
            return self.http.request("PATCH", self.base + f"/{eid}", token=token,
                                     json_body=self._event(payload, partial=True))
        if action == "delete_event":
            _expect(operation, Operation.DELETE, action)
            return self.http.request("DELETE", self.base + f"/{eid}", token=token)
        raise ConnectorError(f"Unsupported Outlook Calendar action: {action}")

    @classmethod
    def _iso(cls, value: Any, name: str) -> str:
        text = _text(value, name, maximum=40)
        if not cls._ISO.match(text):
            raise ConnectorError(f"{name} must be an ISO-8601 date-time.")
        return text

    @classmethod
    def _when(cls, value: Any, name: str) -> dict[str, str]:
        if not isinstance(value, dict) or "dateTime" not in value or set(value) - {"dateTime", "timeZone"}:
            raise ConnectorError(f"Calendar {name} requires dateTime and optional timeZone.")
        return {"dateTime": cls._iso(value["dateTime"], name),
                "timeZone": _text(value.get("timeZone", "UTC"), "timeZone", maximum=64)}

    @classmethod
    def _event(cls, payload: Mapping[str, Any], *, partial: bool = False) -> dict[str, Any]:
        allowed = {"summary", "description", "location", "start", "end", "attendees"}
        if set(payload) - allowed - ({"event_id"} if partial else set()):
            raise ConnectorError("Calendar event contains unsupported fields.")
        body: dict[str, Any] = {}
        if "summary" in payload:
            body["subject"] = _text(payload["summary"], "summary", maximum=255)
        if "description" in payload:
            body["body"] = {"contentType": "Text",
                            "content": _text(payload["description"], "description", maximum=8000, required=False)}
        if "location" in payload:
            body["location"] = {"displayName": _text(payload["location"], "location", maximum=500, required=False)}
        if "start" in payload:
            body["start"] = cls._when(payload["start"], "start")
        if "end" in payload:
            body["end"] = cls._when(payload["end"], "end")
        if "attendees" in payload:
            value = payload["attendees"]
            if not isinstance(value, list) or len(value) > 50 or any(not isinstance(i, dict) for i in value):
                raise ConnectorError("Invalid Calendar attendees.")
            body["attendees"] = [{"emailAddress": {"address": _address(i.get("email"), "attendee")},
                                  "type": "required"} for i in value]
        if not partial and not {"subject", "start", "end"}.issubset(body):
            raise ConnectorError("Calendar event requires summary, start and end.")
        return body
