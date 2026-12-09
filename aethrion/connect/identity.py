"""Per-user opaque API tokens for CONNECT. Tokens are shown once and stored as hashes."""
from __future__ import annotations

from contextlib import closing
import hashlib
import os
from pathlib import Path
import secrets
import sqlite3
import time
import uuid

from .contracts import ConnectorPrincipal


class ConnectIdentityError(RuntimeError):
    pass


class ConnectIdentityStore:
    """Minimal first-party identity token store for CONNECT API principals.

    Tokens are high-entropy bearer credentials, not passwords. The raw token is
    returned only by issue_token() and is never stored or logged.
    """

    PREFIX = "aethrion_connect_"

    def __init__(self, database: str | Path):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @classmethod
    def from_environment(cls) -> "ConnectIdentityStore":
        path = os.environ.get("AETHRION_CONNECT_DATABASE", "data/connect/connect.sqlite3")
        return cls(path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _initialize(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS connect_users (
                    user_id TEXT PRIMARY KEY,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS connect_api_tokens (
                    token_id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL UNIQUE,
                    user_id TEXT NOT NULL REFERENCES connect_users(user_id),
                    label TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    last_used_at REAL,
                    revoked_at REAL
                );
                CREATE INDEX IF NOT EXISTS idx_connect_tokens_user
                    ON connect_api_tokens(user_id, created_at);
            """)
        for path in (self.database, Path(str(self.database) + "-wal"), Path(str(self.database) + "-shm")):
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        try:
            os.chmod(self.database.parent, 0o700)
        except OSError:
            pass

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def issue_token(self, user_id: str, label: str = "default") -> tuple[str, str]:
        if not isinstance(user_id, str) or not user_id.strip() or len(user_id) > 200:
            raise ValueError("user_id must be a non-empty string of at most 200 characters.")
        if not isinstance(label, str) or not label.strip() or len(label) > 100:
            raise ValueError("label must be a non-empty string of at most 100 characters.")
        token = self.PREFIX + secrets.token_urlsafe(32)
        token_id = str(uuid.uuid4())
        now = time.time()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("INSERT OR IGNORE INTO connect_users(user_id,created_at) VALUES(?,?)", (user_id, now))
            conn.execute(
                "INSERT INTO connect_api_tokens(token_id,token_hash,user_id,label,created_at) VALUES(?,?,?,?,?)",
                (token_id, self._hash(token), user_id, label, now),
            )
            conn.execute("COMMIT")
        return token_id, token

    def authenticate(self, token: str) -> ConnectorPrincipal | None:
        if not isinstance(token, str) or not token.startswith(self.PREFIX) or len(token) > 200:
            return None
        token_hash = self._hash(token)
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT token_id,user_id FROM connect_api_tokens WHERE token_hash=? AND revoked_at IS NULL",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE connect_api_tokens SET last_used_at=? WHERE token_id=? AND revoked_at IS NULL",
                (time.time(), row["token_id"]),
            )
        return ConnectorPrincipal(row["user_id"])

    def revoke_token(self, user_id: str, token_id: str) -> bool:
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "UPDATE connect_api_tokens SET revoked_at=? WHERE user_id=? AND token_id=? AND revoked_at IS NULL",
                (time.time(), user_id, token_id),
            )
        return cur.rowcount > 0

    def list_tokens(self, user_id: str) -> list[dict[str, object]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT token_id,label,created_at,last_used_at,revoked_at FROM connect_api_tokens "
                "WHERE user_id=? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]
