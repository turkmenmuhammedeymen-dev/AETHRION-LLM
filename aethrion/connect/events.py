"""Event manager: atomic claim of external event ids so an event is handled at most once."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path


class EventManager:
    MAX_ATTEMPTS = 3

    def __init__(self, path: str | Path):
        self._path = str(path)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS events (user_id TEXT, connector_id TEXT, event_id TEXT, "
                       "state TEXT, attempts INTEGER, updated REAL, PRIMARY KEY (user_id, connector_id, event_id))")

    def _db(self):
        return sqlite3.connect(self._path, timeout=10)

    def claim(self, user_id: str, connector_id: str, event_id: str) -> bool:
        """True exactly once per event (or again for a failed one, up to MAX_ATTEMPTS)."""
        with self._lock, self._db() as db:
            row = db.execute("SELECT state,attempts FROM events WHERE user_id=? AND connector_id=? AND event_id=?",
                             (user_id, connector_id, event_id)).fetchone()
            if row is None:
                db.execute("INSERT INTO events VALUES (?,?,?,?,?,?)",
                           (user_id, connector_id, event_id, "claimed", 1, time.time()))
                return True
            if row[0] == "failed" and row[1] < self.MAX_ATTEMPTS:
                db.execute("UPDATE events SET state='claimed', attempts=attempts+1, updated=? "
                           "WHERE user_id=? AND connector_id=? AND event_id=?",
                           (time.time(), user_id, connector_id, event_id))
                return True
            return False

    def finish(self, user_id: str, connector_id: str, event_id: str, ok: bool) -> None:
        with self._lock, self._db() as db:
            db.execute("UPDATE events SET state=?, updated=? WHERE user_id=? AND connector_id=? AND event_id=?",
                       ("done" if ok else "failed", time.time(), user_id, connector_id, event_id))

    def state(self, user_id: str, connector_id: str, event_id: str) -> str | None:
        with self._lock, self._db() as db:
            row = db.execute("SELECT state FROM events WHERE user_id=? AND connector_id=? AND event_id=?",
                             (user_id, connector_id, event_id)).fetchone()
        return row[0] if row else None
