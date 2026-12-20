"""Atomic local persistence for CopyRepo UI (history capped at 50, shortlist, defaults)."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from copyrepo.models import AuditResult, ScoredRepo
from copyrepo.security import ScanReport

MAX_HISTORY_ENTRIES = 50

DEFAULT_FILTERS: dict[str, Any] = {
    "stack": "python",
    "top_k": 3,
    "min_stars": 20,
    "max_age_days": 540,
    "allow_agpl": False,
    "prefer_docker": False,
    "ecosystems_mailto": "",
}


def default_workspace_path() -> Path:
    override = os.environ.get("COPYREPO_UI_WORKSPACE_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    return Path("~/.cache/copyrepo/ui_workspace.json").expanduser()


class WorkspaceStore:
    """Thread-safe JSON store separate from the core's SQLite cache.db."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path).expanduser() if path is not None else default_workspace_path()
        self._lock = threading.RLock()

    def _empty_state(self) -> dict[str, Any]:
        return {
            "version": 1,
            "defaults": dict(DEFAULT_FILTERS),
            "history": [],
            "shortlist": [],
        }

    def _read_unlocked(self) -> dict[str, Any]:
        if not self.path.is_file():
            return self._empty_state()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self._empty_state()
        if not isinstance(raw, dict):
            return self._empty_state()

        state = self._empty_state()
        if isinstance(raw.get("defaults"), dict):
            merged = dict(DEFAULT_FILTERS)
            for k in DEFAULT_FILTERS:
                if k in raw["defaults"]:
                    merged[k] = raw["defaults"][k]
            state["defaults"] = merged
        if isinstance(raw.get("history"), list):
            state["history"] = [
                item for item in raw["history"] if isinstance(item, dict)
            ][:MAX_HISTORY_ENTRIES]
        if isinstance(raw.get("shortlist"), list):
            state["shortlist"] = [
                item for item in raw["shortlist"] if isinstance(item, dict)
            ]
        return state

    def _write_unlocked(self, state: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex[:8]}.tmp")
        payload = json.dumps(state, ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        for attempt in range(10):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.02)

    # ── Defaults ──────────────────────────────────────────────────────────────

    def get_defaults(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._read_unlocked()["defaults"])

    def update_defaults(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            state = self._read_unlocked()
            current = dict(state["defaults"])
            if "stack" in updates:
                val = str(updates["stack"] or "").strip().lower()
                current["stack"] = val
            if "top_k" in updates:
                current["top_k"] = max(1, min(5, int(updates["top_k"])))
            if "min_stars" in updates:
                current["min_stars"] = max(0, int(updates["min_stars"]))
            if "max_age_days" in updates:
                current["max_age_days"] = max(1, int(updates["max_age_days"]))
            if "allow_agpl" in updates:
                current["allow_agpl"] = bool(updates["allow_agpl"])
            if "prefer_docker" in updates:
                current["prefer_docker"] = bool(updates["prefer_docker"])
            if "ecosystems_mailto" in updates:
                raw_mail = str(updates["ecosystems_mailto"] or "").strip()
                if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_mail):
                    raise ValueError("Invalid control character in ecosystems_mailto.")
                current["ecosystems_mailto"] = raw_mail[:200]
            state["defaults"] = current
            self._write_unlocked(state)
            return dict(current)

    # ── History (strictly capped at MAX_HISTORY_ENTRIES = 50) ─────────────────

    def record_audit(
        self,
        result: AuditResult,
        *,
        created_at: datetime | None = None,
    ) -> dict[str, Any]:
        ts = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        entry_id = uuid.uuid4().hex[:12]
        total_repos = sum(len(r.top_repos) for r in result.results)
        entry: dict[str, Any] = {
            "id": entry_id,
            "kind": "audit",
            "created_at": ts.isoformat(),
            "stack": result.request.stack,
            "targets_summary": [
                {"name": t.name, "queries": list(t.queries)}
                for t in result.request.targets
            ],
            "total_repos": total_repos,
            "result": result.model_dump(mode="json"),
        }
        with self._lock:
            state = self._read_unlocked()
            history: list[dict[str, Any]] = [entry, *state["history"]]
            state["history"] = history[:MAX_HISTORY_ENTRIES]
            self._write_unlocked(state)
        return entry

    def record_scan(
        self,
        report: ScanReport,
        *,
        created_at: datetime | None = None,
    ) -> dict[str, Any]:
        ts = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        entry_id = uuid.uuid4().hex[:12]
        entry: dict[str, Any] = {
            "id": entry_id,
            "kind": "scan",
            "created_at": ts.isoformat(),
            "target_full_name": report.target.full_name,
            "original_url": report.target.original_url,
            "commit_sha": report.target.commit_sha,
            "risk_score": report.risk_score,
            "verdict": report.verdict,
            "malware_count": len(report.findings),
            "hygiene_count": len(report.hygiene_findings),
            "report": report.model_dump(mode="json"),
        }
        with self._lock:
            state = self._read_unlocked()
            history: list[dict[str, Any]] = [entry, *state["history"]]
            state["history"] = history[:MAX_HISTORY_ENTRIES]
            self._write_unlocked(state)
        return entry

    def list_history(self, include_results: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            history = self._read_unlocked()["history"]
            if include_results:
                return list(history)
            return [
                {k: v for k, v in item.items() if k not in ("result", "report")}
                for item in history
            ]

    def get_history_entry(self, entry_id: str) -> dict[str, Any] | None:
        clean_id = (entry_id or "").strip()
        with self._lock:
            for item in self._read_unlocked()["history"]:
                if item.get("id") == clean_id:
                    return dict(item)
        return None

    def delete_history_entry(self, entry_id: str) -> bool:
        clean_id = (entry_id or "").strip()
        with self._lock:
            state = self._read_unlocked()
            before = len(state["history"])
            state["history"] = [
                item for item in state["history"] if item.get("id") != clean_id
            ]
            if len(state["history"]) == before:
                return False
            self._write_unlocked(state)
            return True

    # ── Shortlist (saved candidate repos + engineering notes) ─────────────────

    def list_shortlist(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._read_unlocked()["shortlist"])

    def upsert_shortlist(
        self,
        scored_repo: ScoredRepo | dict[str, Any],
        *,
        note: str = "",
    ) -> dict[str, Any]:
        validated = (
            scored_repo
            if isinstance(scored_repo, ScoredRepo)
            else ScoredRepo.model_validate(scored_repo)
        )
        full_name = validated.repo.full_name
        key = full_name.lower()
        now_iso = datetime.now(timezone.utc).isoformat()
        record = {
            "full_name": full_name,
            "target_name": validated.target_name,
            "note": str(note or "").strip()[:500],
            "saved_at": now_iso,
            "scored_repo": validated.model_dump(mode="json"),
        }
        with self._lock:
            state = self._read_unlocked()
            updated: list[dict[str, Any]] = []
            replaced = False
            for existing in state["shortlist"]:
                if str(existing.get("full_name", "")).lower() == key:
                    record["saved_at"] = existing.get("saved_at", now_iso)
                    updated.append(record)
                    replaced = True
                else:
                    updated.append(existing)
            if not replaced:
                updated.insert(0, record)
            state["shortlist"] = updated
            self._write_unlocked(state)
        return record

    def delete_shortlist(self, full_name: str) -> bool:
        key = (full_name or "").strip().lower()
        if not key:
            return False
        with self._lock:
            state = self._read_unlocked()
            before = len(state["shortlist"])
            state["shortlist"] = [
                item
                for item in state["shortlist"]
                if str(item.get("full_name", "")).lower() != key
            ]
            if len(state["shortlist"]) == before:
                return False
            self._write_unlocked(state)
            return True
