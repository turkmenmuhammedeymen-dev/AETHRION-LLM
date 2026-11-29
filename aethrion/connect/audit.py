"""Append-only audit log. Every record is passed through ``redact`` first."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from aethrion.connect.core import redact


class AuditLogger:
    def __init__(self, path: str | Path):
        self._path = str(path)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, "
                       "user_id TEXT, principal TEXT, connector_id TEXT, action TEXT, outcome TEXT, detail TEXT)")

    def _db(self):
        return sqlite3.connect(self._path, timeout=10)

    def log(self, user_id: str, principal: str, connector_id: str, action: str, outcome: str,
            detail: Mapping[str, Any] | str = "") -> None:
        text = json.dumps(redact(detail), ensure_ascii=False, default=str)[:2000]
        with self._lock, self._db() as db:
            db.execute("INSERT INTO audit (ts,user_id,principal,connector_id,action,outcome,detail) "
                       "VALUES (?,?,?,?,?,?,?)",
                       (time.time(), user_id, principal, connector_id, action, outcome, text))

    def recent(self, user_id: str, limit: int = 50, errors_only: bool = False) -> list[dict]:
        sql = ("SELECT ts,principal,connector_id,action,outcome,detail FROM audit WHERE user_id=?"
               + (" AND outcome!='ok'" if errors_only else "") + " ORDER BY id DESC LIMIT ?")
        with self._lock, self._db() as db:
            rows = db.execute(sql, (user_id, min(int(limit), 500))).fetchall()
        keys = ("ts", "principal", "connector", "action", "outcome", "detail")
        return [dict(zip(keys, r)) for r in rows]
