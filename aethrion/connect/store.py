"""Encrypted SQLite credential vault, per-user grants, audit and idempotency state."""
from __future__ import annotations

import json
import os
import hashlib
from contextlib import closing
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class ConnectStoreError(RuntimeError):
    pass


class ConnectStore:
    """Persistent CONNECT store. A 32-byte AES-256-GCM key is mandatory."""

    def __init__(self, database: str | Path, encryption_key: bytes):
        if not isinstance(encryption_key, bytes) or len(encryption_key) != 32:
            raise ValueError("CONNECT encryption key must be exactly 32 bytes.")
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.database.parent, 0o700)
        except OSError:
            pass
        self._cipher = AESGCM(encryption_key)
        self._initialize()

    @classmethod
    def from_environment(cls) -> "ConnectStore":
        raw_key = os.environ.get("AETHRION_CONNECT_MASTER_KEY", "")
        if not raw_key:
            raise ConnectStoreError("AETHRION_CONNECT_MASTER_KEY is not configured.")
        try:
            import base64
            key = base64.urlsafe_b64decode(raw_key.encode("ascii"))
        except Exception as exc:
            raise ConnectStoreError("AETHRION_CONNECT_MASTER_KEY must be URL-safe base64.") from exc
        database = os.environ.get("AETHRION_CONNECT_DATABASE", "data/connect/connect.sqlite3")
        return cls(database, key)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _initialize(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS credentials (
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    credential_name TEXT NOT NULL,
                    nonce BLOB NOT NULL,
                    ciphertext BLOB NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (user_id, provider, credential_name)
                );
                CREATE TABLE IF NOT EXISTS grants (
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    resource_scope TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    granted_at REAL NOT NULL,
                    PRIMARY KEY (user_id, provider, actor_id, operation, resource_scope)
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    action TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rate_limits (
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    bucket_hash TEXT NOT NULL,
                    window_start INTEGER NOT NULL,
                    count INTEGER NOT NULL,
                    PRIMARY KEY (user_id, provider, bucket_hash, window_start)
                );
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    redirect_uri TEXT NOT NULL,
                    verifier_nonce BLOB NOT NULL,
                    verifier_ciphertext BLOB NOT NULL,
                    expires_at REAL NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS idempotency (
                    user_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_json TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (user_id, provider, idempotency_key)
                );
            """)

            grant_columns = {row["name"] for row in conn.execute("PRAGMA table_info(grants)").fetchall()}
            if "actor_id" not in grant_columns:
                # Existing user grants were created for the CHAT-facing API only.
                # Do not silently expand them to every specialist agent.
                conn.executescript("""
                    ALTER TABLE grants RENAME TO grants_legacy;
                    CREATE TABLE grants (
                        user_id TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        operation TEXT NOT NULL,
                        resource_scope TEXT NOT NULL,
                        actor_id TEXT NOT NULL,
                        granted_at REAL NOT NULL,
                        PRIMARY KEY (user_id, provider, actor_id, operation, resource_scope)
                    );
                    INSERT INTO grants(user_id,provider,operation,resource_scope,actor_id,granted_at)
                    SELECT user_id,provider,operation,resource_scope,'chat',granted_at FROM grants_legacy;
                    DROP TABLE grants_legacy;
                """)
        for candidate in (
            self.database,
            Path(str(self.database) + "-wal"),
            Path(str(self.database) + "-shm"),
        ):
            try:
                os.chmod(candidate, 0o600)
            except OSError:
                pass

    @staticmethod
    def _aad(user_id: str, provider: str, name: str) -> bytes:
        return ("aethrion-connect-v1\0" + user_id + "\0" + provider + "\0" + name).encode("utf-8")

    def put_credential(self, user_id: str, provider: str, name: str, value: dict[str, Any]) -> None:
        if not all(isinstance(x, str) and x.strip() for x in (user_id, provider, name)):
            raise ValueError("Credential owner, provider and name are required.")
        if not isinstance(value, dict):
            raise TypeError("Credential value must be a JSON object.")
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        nonce = secrets.token_bytes(12)
        encrypted = self._cipher.encrypt(nonce, raw, self._aad(user_id, provider, name))
        now = time.time()
        with closing(self._connect()) as conn:
            conn.execute("""
                INSERT INTO credentials(user_id,provider,credential_name,nonce,ciphertext,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(user_id,provider,credential_name) DO UPDATE SET
                    nonce=excluded.nonce,ciphertext=excluded.ciphertext,updated_at=excluded.updated_at
            """, (user_id, provider, name, nonce, encrypted, now, now))

    def get_credential(self, user_id: str, provider: str, name: str = "oauth") -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT nonce,ciphertext FROM credentials WHERE user_id=? AND provider=? AND credential_name=?",
                (user_id, provider, name),
            ).fetchone()
        if row is None:
            return None
        try:
            raw = self._cipher.decrypt(row["nonce"], row["ciphertext"], self._aad(user_id, provider, name))
            value = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ConnectStoreError("Credential authentication/decryption failed.") from exc
        if not isinstance(value, dict):
            raise ConnectStoreError("Stored credential payload is not an object.")
        return value

    def delete_credential(self, user_id: str, provider: str, name: str = "oauth") -> bool:
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "DELETE FROM credentials WHERE user_id=? AND provider=? AND credential_name=?",
                (user_id, provider, name),
            )
        return cur.rowcount > 0

    def revoke_provider_grants(self, user_id: str, provider: str) -> int:
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "DELETE FROM grants WHERE user_id=? AND provider=?",
                (user_id, provider),
            )
        return cur.rowcount

    def grant(
        self, user_id: str, provider: str, operation: str, resource_scope: str, actor_id: str = "chat"
    ) -> None:
        import re
        if operation not in {"read", "draft", "send", "modify", "delete"}:
            raise ValueError("Unsupported connector operation.")
        if not isinstance(actor_id, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", actor_id):
            raise ValueError("Invalid connector actor_id.")
        now = time.time()
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO grants(user_id,provider,operation,resource_scope,actor_id,granted_at) "
                "VALUES(?,?,?,?,?,?)",
                (user_id, provider, operation, resource_scope, actor_id, now),
            )

    def revoke(
        self, user_id: str, provider: str, operation: str, resource_scope: str, actor_id: str = "chat"
    ) -> bool:
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "DELETE FROM grants WHERE user_id=? AND provider=? AND operation=? AND resource_scope=? AND actor_id=?",
                (user_id, provider, operation, resource_scope, actor_id),
            )
        return cur.rowcount > 0

    def list_grants(self, user_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT provider,operation,resource_scope,actor_id,granted_at FROM grants "
                "WHERE user_id=? ORDER BY provider,actor_id,operation,resource_scope",
                (user_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def has_grant(
        self, user_id: str, provider: str, operation: str, resource_scope: str, actor_id: str = "chat"
    ) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM grants WHERE user_id=? AND provider=? AND operation=? AND resource_scope=? AND actor_id=?",
                (user_id, provider, operation, resource_scope, actor_id),
            ).fetchone()
        return row is not None

    def record_audit(
        self, request_id: str, user_id: str, provider: str, operation: str,
        action: str, outcome: str, detail: dict[str, Any] | None = None,
    ) -> None:
        # Never pass provider payloads, message bodies, OAuth tokens or secrets here.
        safe_detail = detail or {}
        rendered = json.dumps(safe_detail, ensure_ascii=False, separators=(",", ":"))[:2000]
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO audit_events(request_id,user_id,provider,operation,action,outcome,detail,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (request_id, user_id, provider, operation, action, outcome, rendered, time.time()),
            )

    def consume_rate_limit(
        self, user_id: str, provider: str, bucket_key: str, *, limit: int, window_seconds: int
    ) -> bool:
        if not isinstance(bucket_key, str) or not bucket_key or len(bucket_key) > 500:
            raise ValueError("rate-limit bucket key must be a non-empty string.")
        if type(limit) is not int or limit < 1 or type(window_seconds) is not int or window_seconds < 1:
            raise ValueError("rate-limit limit and window must be positive integers.")
        bucket_hash = hashlib.sha256(bucket_key.encode("utf-8")).hexdigest()
        now = int(time.time())
        window_start = now - (now % window_seconds)
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT count FROM rate_limits WHERE user_id=? AND provider=? AND bucket_hash=? AND window_start=?",
                (user_id, provider, bucket_hash, window_start),
            ).fetchone()
            current = int(row["count"]) if row else 0
            if current >= limit:
                conn.execute("COMMIT")
                return False
            conn.execute(
                "INSERT INTO rate_limits VALUES(?,?,?,?,?) "
                "ON CONFLICT(user_id,provider,bucket_hash,window_start) DO UPDATE SET count=excluded.count",
                (user_id, provider, bucket_hash, window_start, current + 1),
            )
            conn.execute("COMMIT")
        return True

    def create_oauth_state(
        self, user_id: str, provider: str, redirect_uri: str, verifier: str, *, ttl_seconds: int = 600
    ) -> str:
        if not all(isinstance(value, str) and value.strip() for value in (user_id, provider, redirect_uri, verifier)):
            raise ValueError("OAuth user, provider, redirect URI and PKCE verifier are required.")
        if type(ttl_seconds) is not int or not 60 <= ttl_seconds <= 900:
            raise ValueError("OAuth state TTL must be between 60 and 900 seconds.")
        import hashlib
        state = secrets.token_urlsafe(32)
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        nonce = secrets.token_bytes(12)
        aad = ("aethrion-connect-oauth-v1\0" + state_hash + "\0" + user_id + "\0" + provider).encode("utf-8")
        encrypted = self._cipher.encrypt(nonce, verifier.encode("utf-8"), aad)
        now = time.time()
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO oauth_states VALUES(?,?,?,?,?,?,?,?)",
                (state_hash, user_id, provider, redirect_uri, nonce, encrypted, now + ttl_seconds, now),
            )
        return state

    def consume_oauth_state(
        self, state: str, user_id: str, provider: str, redirect_uri: str
    ) -> str | None:
        if not isinstance(state, str) or not state or len(state) > 500:
            return None
        import hashlib
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM oauth_states WHERE state_hash=?", (state_hash,)).fetchone()
            conn.execute("DELETE FROM oauth_states WHERE state_hash=?", (state_hash,))
            conn.execute("DELETE FROM oauth_states WHERE expires_at<=?", (time.time(),))
            conn.execute("COMMIT")
        if row is None or row["expires_at"] <= time.time():
            return None
        if row["user_id"] != user_id or row["provider"] != provider or row["redirect_uri"] != redirect_uri:
            return None
        aad = ("aethrion-connect-oauth-v1\0" + state_hash + "\0" + user_id + "\0" + provider).encode("utf-8")
        try:
            return self._cipher.decrypt(row["verifier_nonce"], row["verifier_ciphertext"], aad).decode("utf-8")
        except Exception as exc:
            raise ConnectStoreError("OAuth PKCE verifier authentication failed.") from exc

    def consume_oauth_state_for_callback(
        self, state: str, provider: str, redirect_uri: str
    ) -> tuple[str, str] | None:
        """Consume a one-time callback state and return its bound user and PKCE verifier."""
        if not isinstance(state, str) or not state or len(state) > 500:
            return None
        if not isinstance(provider, str) or not provider or not isinstance(redirect_uri, str) or not redirect_uri:
            return None
        state_hash = hashlib.sha256(state.encode("utf-8")).hexdigest()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM oauth_states WHERE state_hash=?", (state_hash,)).fetchone()
            conn.execute("DELETE FROM oauth_states WHERE state_hash=?", (state_hash,))
            conn.execute("DELETE FROM oauth_states WHERE expires_at<=?", (time.time(),))
            conn.execute("COMMIT")
        if row is None or row["expires_at"] <= time.time():
            return None
        if row["provider"] != provider or row["redirect_uri"] != redirect_uri:
            return None
        user_id = row["user_id"]
        aad = ("aethrion-connect-oauth-v1\0" + state_hash + "\0" + user_id + "\0" + provider).encode("utf-8")
        try:
            verifier = self._cipher.decrypt(row["verifier_nonce"], row["verifier_ciphertext"], aad).decode("utf-8")
        except Exception as exc:
            raise ConnectStoreError("OAuth PKCE verifier authentication failed.") from exc
        return user_id, verifier

    def reserve_idempotency(self, user_id: str, provider: str, key: str, request_id: str) -> str:
        now = time.time()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT status,result_json FROM idempotency WHERE user_id=? AND provider=? AND idempotency_key=?",
                (user_id, provider, key),
            ).fetchone()
            if row:
                conn.execute("COMMIT")
                return row["status"]
            conn.execute(
                "INSERT INTO idempotency VALUES(?,?,?,?,?,?,?,?)",
                (user_id, provider, key, request_id, "pending", None, now, now),
            )
            conn.execute("COMMIT")
        return "new"

    def finish_idempotency(self, user_id: str, provider: str, key: str, status: str) -> None:
        if status not in {"completed", "failed"}:
            raise ValueError("Idempotency status must be completed or failed.")
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE idempotency SET status=?,result_json=NULL,updated_at=? WHERE user_id=? AND provider=? AND idempotency_key=?",
                (status, time.time(), user_id, provider, key),
            )

    def audit_events(self, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500.")
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT request_id,provider,operation,action,outcome,detail,created_at FROM audit_events WHERE user_id=? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]
