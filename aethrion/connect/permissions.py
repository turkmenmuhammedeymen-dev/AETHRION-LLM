"""Permission manager: default deny, least privilege, per (user, principal, connector)."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from aethrion.connect.core import Permission, PermissionDenied, check_id


class PermissionManager:
    def __init__(self, path: str | Path):
        self._path = str(path)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS grants (user_id TEXT, principal TEXT, connector_id TEXT, "
                       "permission TEXT, PRIMARY KEY (user_id, principal, connector_id, permission))")

    def _db(self):
        return sqlite3.connect(self._path, timeout=10)

    def grant(self, user_id: str, principal: str, connector_id: str, permissions) -> None:
        for kind, v in (("user", user_id), ("principal", principal), ("connector", connector_id)):
            check_id(kind, v)
        perms = [Permission(p) for p in permissions]
        with self._lock, self._db() as db:
            db.executemany("INSERT OR IGNORE INTO grants VALUES (?,?,?,?)",
                           [(user_id, principal, connector_id, p.value) for p in perms])

    def revoke(self, user_id: str, principal: str | None = None, connector_id: str | None = None) -> int:
        check_id("user", user_id)
        sql, args = "DELETE FROM grants WHERE user_id=?", [user_id]
        if principal is not None:
            sql += " AND principal=?"; args.append(principal)
        if connector_id is not None:
            sql += " AND connector_id=?"; args.append(connector_id)
        with self._lock, self._db() as db:
            return db.execute(sql, args).rowcount

    def allowed(self, user_id: str, principal: str, connector_id: str) -> set[Permission]:
        with self._lock, self._db() as db:
            rows = db.execute("SELECT permission FROM grants WHERE user_id=? AND principal=? AND connector_id=?",
                              (user_id, principal, connector_id)).fetchall()
        return {Permission(r[0]) for r in rows}

    def require(self, user_id: str, principal: str, connector_id: str, permission: Permission) -> None:
        if permission not in self.allowed(user_id, principal, connector_id):
            raise PermissionDenied(f"{principal} lacks '{permission.value}' on {connector_id}")

    def listing(self, user_id: str) -> list[dict]:
        with self._lock, self._db() as db:
            rows = db.execute("SELECT principal, connector_id, permission FROM grants WHERE user_id=? "
                              "ORDER BY principal, connector_id, permission", (user_id,)).fetchall()
        return [{"principal": a, "connector": b, "permission": c} for a, b, c in rows]
