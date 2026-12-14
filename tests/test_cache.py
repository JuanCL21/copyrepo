"""Unit tests for SQLite WAL cache layer."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from copyrepo.cache import SQLiteCache, make_cache_key


def test_wal_mode_and_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "cache.db"
    with SQLiteCache(db_path, default_ttl_seconds=3600) as cache:
        assert cache.available is True
        assert cache.journal_mode() == "wal"

        key = make_cache_key("github", "Owner/Repo")
        assert key == "github::owner/repo"
        assert cache.get(key) is None

        payload = {"stars": 1234, "tags": ["pdf", "python"]}
        assert cache.set(key, payload) is True
        assert cache.get(key) == payload

        updated = {"stars": 2000}
        assert cache.set(key, updated) is True
        assert cache.get(key) == updated


def test_ttl_expiration_and_purge(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    with SQLiteCache(db_path, default_ttl_seconds=3600) as cache:
        assert cache.set("short", {"ok": True}, ttl_seconds=1) is True
        assert cache.set("long", {"ok": True}, ttl_seconds=3600) is True

        # Force expiration timestamp in the past without sleeping.
        assert cache._conn is not None
        cache._conn.execute(
            "UPDATE cache_entries SET expires_at = ? WHERE cache_key = ?",
            (time.time() - 10, "short"),
        )
        cache._conn.commit()

        assert cache.get("short") is None
        assert cache.get("long") == {"ok": True}

        # Re-insert expired entry and verify purge_expired removes only it.
        cache._conn.execute(
            "INSERT INTO cache_entries (cache_key, payload, expires_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            ("expired_2", '{"x":1}', time.time() - 5, time.time() - 10),
        )
        cache._conn.commit()

        removed = cache.purge_expired()
        assert removed == 1
        assert cache.get("long") == {"ok": True}


def test_corrupt_json_eviction(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    with SQLiteCache(db_path, default_ttl_seconds=3600) as cache:
        assert cache._conn is not None
        cache._conn.execute(
            "INSERT INTO cache_entries (cache_key, payload, expires_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            ("bad_json", "{not-valid-json", time.time() + 3600, time.time()),
        )
        cache._conn.commit()

        assert cache.get("bad_json") is None
        row = cache._conn.execute(
            "SELECT 1 FROM cache_entries WHERE cache_key = 'bad_json'"
        ).fetchone()
        assert row is None


def test_disabled_cache_is_noop(tmp_path: Path) -> None:
    db_path = tmp_path / "never_created.db"
    with SQLiteCache(db_path, enabled=False) as cache:
        assert cache.available is False
        assert cache.set("k", {"v": 1}) is False
        assert cache.get("k") is None
        assert not db_path.exists()


def test_unwritable_path_degrades_gracefully(tmp_path: Path) -> None:
    # Passing a directory path as the SQLite file triggers an open failure.
    dir_as_file = tmp_path / "existing_dir"
    dir_as_file.mkdir()
    with SQLiteCache(dir_as_file) as cache:
        assert cache.available is False
        assert cache.set("k", {"v": 1}) is False
        assert cache.get("k") is None
        assert cache.purge_expired() == 0
        # Ensure delete does not raise either.
        cache.delete("k")
