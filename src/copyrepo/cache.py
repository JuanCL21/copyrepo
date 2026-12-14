"""SQLite WAL-mode cache with configurable TTL and graceful no-op degradation."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("copyrepo.cache")


def make_cache_key(namespace: str, *parts: str) -> str:
    """Build a deterministic, normalized cache key."""
    normalized = [namespace.strip().lower()]
    normalized.extend(part.strip().lower() for part in parts)
    return "::".join(normalized)


class SQLiteCache:
    """Thread-safe SQLite WAL cache that degrades cleanly on storage failures."""

    def __init__(
        self,
        db_path: Path,
        default_ttl_seconds: int = 86400,
        enabled: bool = True,
    ) -> None:
        self.db_path = Path(db_path).expanduser()
        self.default_ttl_seconds = max(0, int(default_ttl_seconds))
        self.enabled = enabled
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._available = False

        if self.enabled:
            self._init_db()

    @property
    def available(self) -> bool:
        """Whether the underlying SQLite connection is active."""
        return self.enabled and self._available and self._conn is not None

    def _init_db(self) -> None:
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=5.0,
                check_same_thread=False,
            )
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA temp_store=MEMORY;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache_entries (
                    cache_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_cache_expires_at
                ON cache_entries(expires_at)
                """
            )
            conn.commit()
            self._conn = conn
            self._available = True
        except (OSError, sqlite3.Error) as exc:
            logger.warning("SQLite cache unavailable at %s: %s", self.db_path, exc)
            self._conn = None
            self._available = False

    def get(self, key: str) -> Any | None:
        """Return cached JSON value if present and unexpired, else None."""
        if not self.available or self._conn is None:
            return None

        now = time.time()
        with self._lock:
            try:
                row = self._conn.execute(
                    "SELECT payload, expires_at FROM cache_entries WHERE cache_key = ?",
                    (key,),
                ).fetchone()
                if row is None:
                    return None

                payload, expires_at = row
                if expires_at <= now:
                    self._conn.execute(
                        "DELETE FROM cache_entries WHERE cache_key = ?", (key,)
                    )
                    self._conn.commit()
                    return None

                try:
                    return json.loads(payload)
                except json.JSONDecodeError:
                    self._conn.execute(
                        "DELETE FROM cache_entries WHERE cache_key = ?", (key,)
                    )
                    self._conn.commit()
                    return None
            except sqlite3.Error as exc:
                logger.warning("SQLite cache get failed for %s: %s", key, exc)
                return None

    def set(
        self,
        key: str,
        value: Any,
        ttl_seconds: int | None = None,
    ) -> bool:
        """Store JSON-serializable value with TTL. Returns True on write."""
        if not self.available or self._conn is None:
            return False

        ttl = self.default_ttl_seconds if ttl_seconds is None else ttl_seconds
        if ttl <= 0:
            return False

        try:
            payload = json.dumps(value, separators=(",", ":"), default=str)
        except (TypeError, ValueError) as exc:
            logger.warning("SQLite cache serialization failed for %s: %s", key, exc)
            return False

        now = time.time()
        expires_at = now + ttl
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO cache_entries (cache_key, payload, expires_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        payload = excluded.payload,
                        expires_at = excluded.expires_at,
                        updated_at = excluded.updated_at
                    """,
                    (key, payload, expires_at, now),
                )
                self._conn.commit()
                return True
            except sqlite3.Error as exc:
                logger.warning("SQLite cache set failed for %s: %s", key, exc)
                return False

    def delete(self, key: str) -> None:
        """Remove a single cache entry if present."""
        if not self.available or self._conn is None:
            return
        with self._lock:
            try:
                self._conn.execute(
                    "DELETE FROM cache_entries WHERE cache_key = ?", (key,)
                )
                self._conn.commit()
            except sqlite3.Error as exc:
                logger.warning("SQLite cache delete failed for %s: %s", key, exc)

    def purge_expired(self) -> int:
        """Delete all expired entries and return the number of rows removed."""
        if not self.available or self._conn is None:
            return 0
        now = time.time()
        with self._lock:
            try:
                cursor = self._conn.execute(
                    "DELETE FROM cache_entries WHERE expires_at <= ?", (now,)
                )
                self._conn.commit()
                return max(0, cursor.rowcount)
            except sqlite3.Error as exc:
                logger.warning("SQLite cache purge failed: %s", exc)
                return 0

    def journal_mode(self) -> str | None:
        """Return active SQLite journal mode (for diagnostics/tests)."""
        if not self.available or self._conn is None:
            return None
        with self._lock:
            row = self._conn.execute("PRAGMA journal_mode;").fetchone()
            return str(row[0]).lower() if row else None

    def close(self) -> None:
        """Close the SQLite connection."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None
            self._available = False

    def __enter__(self) -> SQLiteCache:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
