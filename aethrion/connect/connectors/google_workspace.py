"""Google Calendar and Google Drive connectors (official Google REST APIs, OAuth 2.0)."""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any, Mapping

from aethrion.connect.connectors._common import api, need
from aethrion.connect.core import InvalidRequest, Permission, ToolContext, ToolSpec
from aethrion.connect.registry import Connector

CAL = "https://www.googleapis.com/calendar/v3"
DRIVE = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
_ID = re.compile(r"^[A-Za-z0-9_@.%-]{1,256}$")
MAX_DOWNLOAD = 1_000_000


def _id(a: Mapping[str, Any], key: str, default: str | None = None) -> str:
    value = a.get(key, default)
    if not isinstance(value, str) or not _ID.match(value):
        raise InvalidRequest(f"invalid {key}")
    return urllib.parse.quote(value, safe="@.")


class GoogleCalendarConnector(Connector):
    id = "google_calendar"
    name = "Google Calendar"
    provider = "google"
    scopes = {
        Permission.READ: ("https://www.googleapis.com/auth/calendar.readonly",),
        Permission.MODIFY: ("https://www.googleapis.com/auth/calendar.events",),
        Permission.DELETE: ("https://www.googleapis.com/auth/calendar.events",),
    }

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("list_events", Permission.READ, "List events in a time window.",
                     optional=("calendar_id", "time_min", "time_max", "max_results"), handler=self._list),
            ToolSpec("create_event", Permission.MODIFY, "Create an event.",
                     required=("summary", "start", "end"), optional=("calendar_id", "description"),
                     handler=self._create),
            ToolSpec("delete_event", Permission.DELETE, "Delete an event.",
                     required=("event_id",), optional=("calendar_id",), handler=self._delete),
        ]

    def _list(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        params = {"maxResults": max(1, min(int(a.get("max_results", 25)), 250)), "singleEvents": "true",
                  "orderBy": "startTime"}
        for src, dst in (("time_min", "timeMin"), ("time_max", "timeMax")):
            if a.get(src):
                params[dst] = str(a[src])[:40]
        body = api(ctx, "GET", f"{CAL}/calendars/{_id(a, 'calendar_id', 'primary')}/events?" + urllib.parse.urlencode(params))
        return body.get("items", [])

    def _create(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        payload = {"summary": need(a, "summary")[:300], "description": str(a.get("description", ""))[:8000],
                   "start": {"dateTime": need(a, "start")[:40]}, "end": {"dateTime": need(a, "end")[:40]}}
        body = api(ctx, "POST", f"{CAL}/calendars/{_id(a, 'calendar_id', 'primary')}/events", json_body=payload)
        return {"id": body.get("id", "")}

    def _delete(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        api(ctx, "DELETE", f"{CAL}/calendars/{_id(a, 'calendar_id', 'primary')}/events/{_id(a, 'event_id')}")
        return {"ok": True}


class GoogleDriveConnector(Connector):
    id = "google_drive"
    name = "Google Drive"
    provider = "google"
    scopes = {
        Permission.READ: ("https://www.googleapis.com/auth/drive.readonly",),
        Permission.MODIFY: ("https://www.googleapis.com/auth/drive.file",),
        Permission.DELETE: ("https://www.googleapis.com/auth/drive.file",),
    }

    def tools(self) -> list[ToolSpec]:
        return [
            ToolSpec("list_files", Permission.READ, "List files (name query optional).",
                     optional=("name_contains", "page_size"), handler=self._list),
            ToolSpec("get_file", Permission.READ, "File metadata.", required=("file_id",), handler=self._meta),
            ToolSpec("read_text", Permission.READ, "Read a text/Google Doc file (untrusted content, size-capped).",
                     required=("file_id",), handler=self._read),
            ToolSpec("create_text_file", Permission.MODIFY, "Create a text file.",
                     required=("name", "content"), handler=self._create),
            ToolSpec("delete_file", Permission.DELETE, "Delete a file created by this app.",
                     required=("file_id",), handler=self._delete),
        ]

    def _list(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        params = {"pageSize": max(1, min(int(a.get("page_size", 25)), 100)),
                  "fields": "files(id,name,mimeType,modifiedTime,size)"}
        if a.get("name_contains"):
            term = str(a["name_contains"])[:100].replace("\\", "\\\\").replace("'", "\\'")
            params["q"] = f"name contains '{term}' and trashed = false"
        return api(ctx, "GET", f"{DRIVE}/files?" + urllib.parse.urlencode(params)).get("files", [])

    def _meta(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        return api(ctx, "GET", f"{DRIVE}/files/{_id(a, 'file_id')}?fields=id,name,mimeType,modifiedTime,size")

    def _read(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        fid = _id(a, "file_id")
        meta = api(ctx, "GET", f"{DRIVE}/files/{fid}?fields=mimeType,size")
        mime = meta.get("mimeType", "")
        if mime.startswith("application/vnd.google-apps."):
            url = f"{DRIVE}/files/{fid}/export?mimeType=text/plain"
        elif mime.startswith("text/") or mime in ("application/json",):
            url = f"{DRIVE}/files/{fid}?alt=media"
        else:
            raise InvalidRequest("only text and Google Docs can be read")
        if int(meta.get("size", 0) or 0) > MAX_DOWNLOAD:
            raise InvalidRequest("file too large")
        text = api(ctx, "GET", url, text_limit=MAX_DOWNLOAD)
        return {"text": text if isinstance(text, str) else json.dumps(text)[:MAX_DOWNLOAD]}

    def _create(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        created = api(ctx, "POST", f"{DRIVE}/files", json_body={"name": need(a, "name")[:200], "mimeType": "text/plain"})
        fid = urllib.parse.quote(created.get("id", ""), safe="")
        api(ctx, "PATCH", f"{UPLOAD}/files/{fid}?uploadType=media", raw=need(a, "content").encode()[:MAX_DOWNLOAD],
            content_type="text/plain; charset=utf-8")
        return {"id": created.get("id", "")}

    def _delete(self, ctx: ToolContext, a: Mapping[str, Any]) -> Any:
        api(ctx, "DELETE", f"{DRIVE}/files/{_id(a, 'file_id')}")
        return {"ok": True}
