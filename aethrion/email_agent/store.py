"""Durable ledger: idempotent processing, send log, rate limits. Survives restarts (sqlite)."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

MAX_ATTEMPTS = 3


class MailStore:
    def __init__(self, path: str | Path):
        self._path = str(path)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS processed (message_id TEXT PRIMARY KEY, thread_id TEXT, "
                       "sender TEXT, status TEXT, reason TEXT, reply_id TEXT, attempts INTEGER, updated REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS sends (ts REAL, sender TEXT, thread_id TEXT, kind TEXT)")

    def _db(self):
        return sqlite3.connect(self._path, timeout=10)

    def begin(self, message_id: str, thread_id: str, sender: str) -> bool:
        """Atomic claim. False if already handled (or in progress / out of retries)."""
        with self._lock, self._db() as db:
            row = db.execute("SELECT status, attempts FROM processed WHERE message_id=?", (message_id,)).fetchone()
            now = time.time()
            if row is None:
                db.execute("INSERT INTO processed VALUES (?,?,?,?,?,?,?,?)",
                           (message_id, thread_id, sender, "in_progress", "", "", 1, now))
                return True
            if row[0] == "error" and row[1] < MAX_ATTEMPTS:
                db.execute("UPDATE processed SET status='in_progress', attempts=attempts+1, updated=? WHERE message_id=?",
                           (now, message_id))
                return True
            if row[0] == "in_progress" and now - self._updated(db, message_id) > 900:
                db.execute("UPDATE processed SET attempts=attempts+1, updated=? WHERE message_id=?", (now, message_id))
                return row[1] < MAX_ATTEMPTS      # recover a claim orphaned by a crash
            return False

    @staticmethod
    def _updated(db, message_id: str) -> float:
        return db.execute("SELECT updated FROM processed WHERE message_id=?", (message_id,)).fetchone()[0]

    def finish(self, message_id: str, status: str, reason: str = "", reply_id: str = "") -> None:
        with self._lock, self._db() as db:
            db.execute("UPDATE processed SET status=?, reason=?, reply_id=?, updated=? WHERE message_id=?",
                       (status, reason[:200], reply_id, time.time(), message_id))

    def release(self, message_id: str) -> None:
        """Forget the claim (e.g. model unavailable) so the message is retried without burning attempts."""
        with self._lock, self._db() as db:
            db.execute("DELETE FROM processed WHERE message_id=?", (message_id,))

    def status(self, message_id: str) -> str | None:
        with self._lock, self._db() as db:
            row = db.execute("SELECT status FROM processed WHERE message_id=?", (message_id,)).fetchone()
        return row[0] if row else None

    def record_send(self, sender: str, thread_id: str, kind: str = "reply") -> None:
        with self._lock, self._db() as db:
            db.execute("INSERT INTO sends VALUES (?,?,?,?)", (time.time(), sender, thread_id, kind))

    def count(self, *, since: float, sender: str | None = None, thread_id: str | None = None,
              kind: str = "reply") -> int:
        sql, args = "SELECT COUNT(*) FROM sends WHERE ts>=? AND kind=?", [time.time() - since, kind]
        if sender is not None:
            sql += " AND sender=?"; args.append(sender)
        if thread_id is not None:
            sql += " AND thread_id=?"; args.append(thread_id)
        with self._lock, self._db() as db:
            return db.execute(sql, args).fetchone()[0]
