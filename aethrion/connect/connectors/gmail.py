"""Gmail connector (official Gmail REST API, OAuth 2.0). Read/draft/send/modify/delete are separate."""
from __future__ import annotations

import re
import urllib.parse
from typing import Any, Mapping

from aethrion.connect.connectors._common import api, b64url, build_mime, need
from aethrion.connect.core import InvalidRequest, Permission, ToolContext, ToolSpec
from aethrion.connect.registry import Connector

BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _id(args: Mapping[str, Any], key: str) -> str:
    value = need(args, key)
    if not _ID.match(value):
        raise InvalidRequest(f"invalid {key}")
    return value


class GmailConnector(Connector):
    id = "gmail"
    name = "Gmail"
    provider = "google"
    scopes = {
        Permission.READ: ("https://www.googleapis.com/auth/gmail.readonly",),
        Permission.DRAFT: ("https://www.googleapis.com/auth/gmail.compose",),
        Permission.SEND: ("https://www.googleapis.com/auth/gmail.send",),
        Permission.MODIFY: ("https://www.googleapis.com/auth/gmail.modify",),
        Permission.DELETE: ("https://mail.google.com/",),
    }

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("list_messages", Permission.READ, "List message ids matching a Gmail query.",
                     optional=("query", "max_results"), handler=self._list),
            ToolSpec("get_message", Permission.READ, "Fetch one message (untrusted content).",
                     required=("message_id",), handler=self._get),
            ToolSpec("get_thread", Permission.READ, "Fetch all messages of a thread (untrusted content).",
                     required=("thread_id",), handler=self._thread),
            ToolSpec("create_draft", Permission.DRAFT, "Create a draft (not sent).",
                     required=("to", "subject", "body"), optional=("thread_id", "in_reply_to", "references"),
                     handler=self._draft),
            ToolSpec("send_message", Permission.SEND, "Send a message or an in-thread reply.",
                     required=("to", "subject", "body"), optional=("thread_id", "in_reply_to", "references"),
                     handler=self._send),
            ToolSpec("modify_labels", Permission.MODIFY, "Add/remove labels (e.g. mark read).",
                     required=("message_id",), optional=("add", "remove"), handler=self._labels),
            ToolSpec("delete_message", Permission.DELETE, "Permanently delete a message.",
                     required=("message_id",), handler=self._delete),
        ]

    def _list(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        n = max(1, min(int(a.get("max_results", 20)), 100))
        q = urllib.parse.urlencode({"q": str(a.get("query", ""))[:500], "maxResults": n})
        body = api(ctx, "GET", f"{BASE}/messages?{q}")
        return [{"id": m["id"], "threadId": m.get("threadId", "")} for m in (body.get("messages") or [])]

    def _get(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        return api(ctx, "GET", f"{BASE}/messages/{_id(a, 'message_id')}?format=full")

    def _thread(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        return api(ctx, "GET", f"{BASE}/threads/{_id(a, 'thread_id')}?format=full")

    def _payload(self, a: Mapping[str, Any]) -> dict:
        msg = build_mime(need(a, "to"), need(a, "subject"), need(a, "body"),
                         str(a.get("in_reply_to", "")), str(a.get("references", "")))
        out: dict = {"raw": b64url(msg)}
        if a.get("thread_id"):
            out["threadId"] = _id(a, "thread_id")
        return out

    def _draft(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        body = api(ctx, "POST", f"{BASE}/drafts", json_body={"message": self._payload(a)})
        return {"draft_id": body.get("id", "")}

    def _send(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        body = api(ctx, "POST", f"{BASE}/messages/send", json_body=self._payload(a))
        return {"id": body.get("id", ""), "threadId": body.get("threadId", "")}

    def _labels(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        add = [str(x) for x in (a.get("add") or [])][:10]
        rem = [str(x) for x in (a.get("remove") or [])][:10]
        api(ctx, "POST", f"{BASE}/messages/{_id(a, 'message_id')}/modify",
            json_body={"addLabelIds": add, "removeLabelIds": rem})
        return {"ok": True}

    def _delete(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        api(ctx, "DELETE", f"{BASE}/messages/{_id(a, 'message_id')}")
        return {"ok": True}
