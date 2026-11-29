"""Microsoft Outlook connector (official Microsoft Graph API, OAuth 2.0)."""
from __future__ import annotations

import re
import urllib.parse
from typing import Any, Mapping

from aethrion.connect.connectors._common import api, check_address, header_safe, need
from aethrion.connect.core import InvalidRequest, Permission, ToolContext, ToolSpec
from aethrion.connect.registry import Connector

BASE = "https://graph.microsoft.com/v1.0/me"
_ID = re.compile(r"^[A-Za-z0-9_=+.-]{1,512}$")


def _id(args: Mapping[str, Any], key: str) -> str:
    value = need(args, key)
    if not _ID.match(value):
        raise InvalidRequest(f"invalid {key}")
    return urllib.parse.quote(value, safe="")


class OutlookConnector(Connector):
    id = "outlook"
    name = "Microsoft Outlook"
    provider = "microsoft"
    scopes = {
        Permission.READ: ("offline_access", "https://graph.microsoft.com/Mail.Read"),
        Permission.DRAFT: ("offline_access", "https://graph.microsoft.com/Mail.ReadWrite"),
        Permission.SEND: ("offline_access", "https://graph.microsoft.com/Mail.Send"),
        Permission.MODIFY: ("offline_access", "https://graph.microsoft.com/Mail.ReadWrite"),
        Permission.DELETE: ("offline_access", "https://graph.microsoft.com/Mail.ReadWrite"),
    }

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("list_messages", Permission.READ, "List recent inbox messages.",
                     optional=("unread_only", "max_results"), handler=self._list),
            ToolSpec("get_message", Permission.READ, "Fetch one message (untrusted content).",
                     required=("message_id",), handler=self._get),
            ToolSpec("create_draft", Permission.DRAFT, "Create a draft (not sent).",
                     required=("to", "subject", "body"), handler=self._draft),
            ToolSpec("send_message", Permission.SEND, "Send a new message.",
                     required=("to", "subject", "body"), handler=self._send),
            ToolSpec("reply", Permission.SEND, "Reply in the same conversation.",
                     required=("message_id", "body"), handler=self._reply),
            ToolSpec("mark_read", Permission.MODIFY, "Mark a message read.",
                     required=("message_id",), handler=self._mark_read),
            ToolSpec("delete_message", Permission.DELETE, "Delete a message.",
                     required=("message_id",), handler=self._delete),
        ]

    def _list(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        n = max(1, min(int(a.get("max_results", 20)), 100))
        params = {"$top": n, "$orderby": "receivedDateTime desc", "$select": "id,conversationId,subject,from,receivedDateTime,isRead"}
        if a.get("unread_only"):
            params["$filter"] = "isRead eq false"
        return api(ctx, "GET", f"{BASE}/mailFolders/inbox/messages?" + urllib.parse.urlencode(params)).get("value", [])

    def _get(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        return api(ctx, "GET", f"{BASE}/messages/{_id(a, 'message_id')}")

    @staticmethod
    def _message(a: Mapping[str, Any]) -> dict:
        return {"subject": header_safe("subject", need(a, "subject"), 400),
                "body": {"contentType": "Text", "content": need(a, "body")},
                "toRecipients": [{"emailAddress": {"address": check_address(need(a, "to"))}}]}

    def _draft(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        return {"draft_id": api(ctx, "POST", f"{BASE}/messages", json_body=self._message(a)).get("id", "")}

    def _send(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        api(ctx, "POST", f"{BASE}/sendMail", json_body={"message": self._message(a), "saveToSentItems": True})
        return {"sent": True}

    def _reply(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        api(ctx, "POST", f"{BASE}/messages/{_id(a, 'message_id')}/reply", json_body={"comment": need(a, "body")})
        return {"sent": True}

    def _mark_read(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        api(ctx, "PATCH", f"{BASE}/messages/{_id(a, 'message_id')}", json_body={"isRead": True})
        return {"ok": True}

    def _delete(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        api(ctx, "DELETE", f"{BASE}/messages/{_id(a, 'message_id')}")
        return {"ok": True}
