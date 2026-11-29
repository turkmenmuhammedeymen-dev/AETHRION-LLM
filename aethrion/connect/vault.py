"""Secure token vault: credentials encrypted at rest (Fernet / AES-128-CBC + HMAC).

* Key comes from ``AETHRION_CONNECT_KEY`` (never hardcoded). Missing/invalid key -> fail closed.
* Each record is bound to (user_id, connector_id): the plaintext carries that binding and it is
  re-checked on decrypt, so a record copied to another user's slot cannot be read.
* The vault never logs or returns ciphertext/plaintext in error messages.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from aethrion.connect.core import VaultError, check_id

KEY_ENV = "AETHRION_CONNECT_KEY"


def generate_key() -> str:
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()


class TokenVault:
    def __init__(self, path: str | Path, key: str | None = None):
        key = key if key is not None else os.environ.get(KEY_ENV, "")
        if not key:
            raise VaultError(f"{KEY_ENV} is not set; refusing to store credentials unencrypted")
        try:
            from cryptography.fernet import Fernet
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        except Exception as exc:  # noqa: BLE001 - never echo the key
            raise VaultError("invalid vault key (expected a urlsafe base64 Fernet key)") from exc
        self._path = str(path)
        self._lock = threading.Lock()
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS vault (user_id TEXT, connector_id TEXT, blob BLOB, "
                       "updated REAL, PRIMARY KEY (user_id, connector_id))")

    def _db(self):
        db = sqlite3.connect(self._path, timeout=10)
        return db

    def put(self, user_id: str, connector_id: str, credentials: Mapping[str, Any]) -> None:
        check_id("user", user_id); check_id("connector", connector_id)
        payload = json.dumps({"u": user_id, "c": connector_id, "d": dict(credentials)}).encode()
        blob = self._fernet.encrypt(payload)
        with self._lock, self._db() as db:
            db.execute("INSERT OR REPLACE INTO vault VALUES (?,?,?,?)",
                       (user_id, connector_id, blob, time.time()))

    def get(self, user_id: str, connector_id: str) -> dict[str, Any] | None:
        check_id("user", user_id); check_id("connector", connector_id)
        with self._lock, self._db() as db:
            row = db.execute("SELECT blob FROM vault WHERE user_id=? AND connector_id=?",
                             (user_id, connector_id)).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(self._fernet.decrypt(bytes(row[0])))
        except Exception as exc:  # noqa: BLE001
            raise VaultError("stored credential could not be decrypted") from exc
        if payload.get("u") != user_id or payload.get("c") != connector_id:
            raise VaultError("stored credential does not belong to this user/connector")
        return payload["d"]

    def delete(self, user_id: str, connector_id: str) -> bool:
        check_id("user", user_id); check_id("connector", connector_id)
        with self._lock, self._db() as db:
            cur = db.execute("DELETE FROM vault WHERE user_id=? AND connector_id=?", (user_id, connector_id))
        return cur.rowcount > 0

    def list_connections(self, user_id: str) -> list[str]:
        check_id("user", user_id)
        with self._lock, self._db() as db:
            rows = db.execute("SELECT connector_id FROM vault WHERE user_id=? ORDER BY connector_id",
                              (user_id,)).fetchall()
        return [r[0] for r in rows]
