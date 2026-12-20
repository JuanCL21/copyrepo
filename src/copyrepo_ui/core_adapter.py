"""Read-only adapter layer calling CopyRepo core contracts without modifying src/copyrepo/."""

from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from copyrepo.cache import SQLiteCache
from copyrepo.config import Settings, project_root
from copyrepo.formatter import (
    format_audit_markdown,
    format_human_markdown,
    format_json_output,
    format_prompt_output,
)
from copyrepo.models import AuditRequest, AuditResult, RepoCandidate
from copyrepo.security import (
    ScanReport,
    format_scan_compact,
    format_scan_human,
    format_scan_json,
)

from copyrepo_ui.credentials import (
    KeyringBackend,
    SOURCE_LABELS,
    build_effective_settings,
    resolve_credentials,
)
from copyrepo_ui.messages import (
    CORE_GAPS,
    FLAG_EXPLANATIONS,
    MESSAGES,
    explain_flag,
)
from copyrepo_ui.workspace import WorkspaceStore

PARTIAL_STACK_ALIASES: tuple[str, ...] = (
    "c",
    "cpp",
    "c++",
    "swift",
    "elixir",
    "dart",
    "scala",
)

SUPPORTED_STACKS: tuple[dict[str, Any], ...] = (
    {"id": "", "label": "Cualquier stack", "partial_fit": False},
    {"id": "python", "label": "Python", "partial_fit": False},
    {"id": "typescript", "label": "TypeScript", "partial_fit": False},
    {"id": "javascript", "label": "JavaScript / Node", "partial_fit": False},
    {"id": "rust", "label": "Rust", "partial_fit": False},
    {"id": "go", "label": "Go", "partial_fit": False},
    {"id": "cpp", "label": "C++", "partial_fit": True},
    {"id": "c", "label": "C", "partial_fit": True},
    {"id": "csharp", "label": "C# / .NET", "partial_fit": False},
    {"id": "java", "label": "Java", "partial_fit": False},
    {"id": "kotlin", "label": "Kotlin", "partial_fit": False},
    {"id": "ruby", "label": "Ruby", "partial_fit": False},
    {"id": "php", "label": "PHP", "partial_fit": False},
    {"id": "swift", "label": "Swift", "partial_fit": True},
    {"id": "elixir", "label": "Elixir", "partial_fit": True},
    {"id": "dart", "label": "Dart", "partial_fit": True},
    {"id": "scala", "label": "Scala", "partial_fit": True},
)


def inspect_core_capabilities() -> dict[str, Any]:
    """Introspect core Pydantic models dynamically so v0.4 fields light up automatically."""
    req_fields = set(AuditRequest.model_fields.keys())
    repo_fields = set(RepoCandidate.model_fields.keys())

    supports_profile = "profile" in req_fields
    supports_community = "contributors_count" in repo_fields

    profiles = [
        {"id": "library", "label": "Librería / SDK", "enabled": True, "badge": None},
        {
            "id": "app",
            "label": "Aplicación",
            "enabled": supports_profile,
            "badge": None if supports_profile else "v0.4",
        },
        {
            "id": "hardware",
            "label": "Hardware / Firmware",
            "enabled": supports_profile,
            "badge": None if supports_profile else "v0.4",
        },
    ]

    return {
        "supports_profile": supports_profile,
        "supports_community_signals": supports_community,
        "profiles": profiles,
        "stacks": list(SUPPORTED_STACKS),
        "partial_stack_aliases": list(PARTIAL_STACK_ALIASES),
        "stack_alias_notice": MESSAGES["stack_alias_notice"],
        "flag_explanations": FLAG_EXPLANATIONS,
        "core_gaps": list(CORE_GAPS),
        "is_windows": sys.platform == "win32",
        "docker_available": shutil.which("docker") is not None,
    }


def inspect_env_status(
    settings: Settings | None = None,
    dotenv_path: Path | None = None,
    *,
    workspace: WorkspaceStore | None = None,
    keyring_backend: KeyringBackend | None = None,
    environ: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return boolean presence & source of credentials without EVER exposing secret values."""
    _ = settings
    resolved = resolve_credentials(
        workspace=workspace,
        dotenv_path=dotenv_path,
        keyring_backend=keyring_backend,
        environ=environ,
    )
    return {
        "dotenv_present": resolved.dotenv_present,
        "has_github_token": bool(resolved.github_token),
        "github_token_source": resolved.github_token_source,
        "github_token_source_label": SOURCE_LABELS[resolved.github_token_source],
        "keyring_available": resolved.keyring_available,
        "keyring_has_token": resolved.keyring_has_token,
        "has_ecosystems_mailto": bool(resolved.ecosystems_mailto),
        "ecosystems_mailto_source": resolved.ecosystems_mailto_source,
    }


def _cache_disk_bytes(db_path: Path) -> int:
    resolved = Path(db_path).expanduser()
    total = 0
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{resolved}{suffix}")
        try:
            if candidate.is_file():
                total += candidate.stat().st_size
        except OSError:
            continue
    return total


def inspect_cache_status(settings: Settings | None = None) -> dict[str, Any]:
    """Inspect SQLite cache file size and WAL availability without direct SQL queries (CG-02)."""
    cfg = settings or Settings.from_env()
    db_path = Path(cfg.cache_path).expanduser()
    exists_before = db_path.is_file()
    available = False
    journal_mode: str | None = None

    if exists_before:
        with SQLiteCache(
            db_path,
            default_ttl_seconds=cfg.cache_ttl_seconds,
            enabled=True,
        ) as cache:
            available = cache.available
            journal_mode = cache.journal_mode()

    return {
        "path": str(db_path),
        "exists": db_path.is_file(),
        "available": available,
        "journal_mode": journal_mode,
        "ttl_seconds": cfg.cache_ttl_seconds,
        "size_bytes": _cache_disk_bytes(db_path),
        "clear_all_supported": False,
        "clear_all_gap_id": "CG-02",
    }


def purge_expired_cache(settings: Settings | None = None) -> dict[str, Any]:
    """Purge expired entries strictly through SQLiteCache.purge_expired() (CG-02 compliant).

    If cache.db does not exist yet, returns purged_entries=0 without creating the file.
    """
    cfg = settings or Settings.from_env()
    db_path = Path(cfg.cache_path).expanduser()
    if not db_path.is_file():
        return {
            "purged_entries": 0,
            "available": False,
            "journal_mode": None,
            "size_bytes": 0,
        }
    with SQLiteCache(
        db_path,
        default_ttl_seconds=cfg.cache_ttl_seconds,
        enabled=True,
    ) as cache:
        purged = cache.purge_expired()
        available = cache.available
        journal_mode = cache.journal_mode()

    return {
        "purged_entries": purged,
        "available": available,
        "journal_mode": journal_mode,
        "size_bytes": _cache_disk_bytes(db_path),
    }


def render_exports(
    result: AuditResult,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Render all 4 official deterministic output formats via copyrepo.formatter."""
    cfg = settings or Settings.from_env()
    compact = format_audit_markdown(result, max_chars=cfg.max_output_chars)
    prompt = format_prompt_output(result, max_chars=cfg.max_output_chars)
    human = format_human_markdown(result)
    raw_json = format_json_output(result)
    return {
        "compact": compact,
        "compact_chars": len(compact),
        "compact_max_chars": cfg.max_output_chars,
        "prompt": prompt,
        "prompt_chars": len(prompt),
        "human": human,
        "json": raw_json,
    }


def compute_assay_geometry(score: dict[str, float] | Any) -> dict[str, Any]:
    """Compute 1:1 0-100 Assay Bar widths with risk deduction overlaid on the tail of positives.

    - Each positive segment is positioned on the true 0..100 axis without compression.
    - When a deduction reduces total below positives_sum, the solid segments stop strictly
      at solid_width = max(0, min(total, positives_sum)), and the hatched penalty segment
      spans from penalty_left = solid_width to positives_sum.
    """
    def _val(key: str) -> float:
        raw = score.get(key, 0.0) if isinstance(score, dict) else getattr(score, key, 0.0)
        return max(0.0, float(raw or 0.0))

    maint = _val("maintenance")
    adopt = _val("adoption")
    fit = _val("integration_fit")
    legal = _val("legal_security")
    raw_total = (
        score.get("total", 0.0) if isinstance(score, dict) else getattr(score, "total", 0.0)
    )
    final_total = max(0.0, min(100.0, float(raw_total or 0.0)))

    positives_sum = min(100.0, round(maint + adopt + fit + legal, 2))
    # Account for 1-decimal rounding of total vs 2-decimal sub-scores when no penalty exists
    if positives_sum - final_total <= 0.15:
        solid_width = positives_sum
        penalty_width = 0.0
    else:
        solid_width = round(max(0.0, min(final_total, positives_sum)), 2)
        penalty_width = round(max(0.0, positives_sum - solid_width), 2)

    penalty_left = solid_width

    raw_segments = {
        "maint": round(maint, 2),
        "adopt": round(adopt, 2),
        "fit": round(fit, 2),
        "legal": round(legal, 2),
    }
    solid_segments: dict[str, float] = {}
    cursor = 0.0
    for key, seg_val in (
        ("maint", maint),
        ("adopt", adopt),
        ("fit", fit),
        ("legal", legal),
    ):
        seg_start = cursor
        seg_end = min(100.0, cursor + seg_val)
        vis_w = max(0.0, min(seg_end, solid_width) - seg_start)
        solid_segments[key] = round(vis_w, 2)
        cursor = seg_end

    return {
        "raw_segments": raw_segments,
        "solid_segments": solid_segments,
        "positives_sum": positives_sum,
        "solid_width": solid_width,
        "penalty_left": penalty_left,
        "penalty_width": penalty_width,
    }


_ALLOWED_SCAN_HOSTS = frozenset(
    {"github.com", "www.github.com", "skills.sh", "www.skills.sh"}
)


def validate_scan_url_strict(raw_url: object) -> str:
    """Strictly allow only https://github.com/... and https://skills.sh/... (and www.).

    Rejects http://, file://, IPs, explicit ports, credentials, or lookalike hosts.
    """
    if not isinstance(raw_url, str):
        raise ValueError(MESSAGES["scan_invalid_url"])
    text = raw_url.strip()
    if not text or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in text):
        raise ValueError(MESSAGES["scan_invalid_url"])

    parsed = urlsplit(text)
    if parsed.scheme.lower() != "https":
        raise ValueError(MESSAGES["scan_invalid_url"])
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(MESSAGES["scan_invalid_url"])
    if parsed.port is not None:
        raise ValueError(MESSAGES["scan_invalid_url"])

    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_SCAN_HOSTS:
        raise ValueError(MESSAGES["scan_invalid_url"])

    segments = [s for s in parsed.path.split("/") if s]
    if len(segments) < 2:
        raise ValueError(MESSAGES["scan_invalid_url"])
    return text


def render_scan_exports(report: ScanReport, settings: Settings | None = None) -> dict[str, Any]:
    cfg = settings or Settings.from_env()
    human = format_scan_human(report)
    raw_json = format_scan_json(report)
    compact = format_scan_compact(report, max_chars=cfg.max_output_chars)
    return {
        "human": human,
        "json": raw_json,
        "compact": compact,
    }


def enrich_scan_for_ui(report: ScanReport, settings: Settings | None = None) -> dict[str, Any]:
    return {
        "report": report.model_dump(mode="json"),
        "exports": render_scan_exports(report, settings=settings),
    }


def enrich_result_for_ui(
    result: AuditResult,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Serialize AuditResult along with official exports and human flag descriptions."""
    payload = result.model_dump(mode="json")
    flag_details: dict[str, dict[str, Any]] = {}
    for target_res in result.results:
        for scored in target_res.top_repos:
            for flag in scored.flags:
                if flag not in flag_details:
                    flag_details[flag] = explain_flag(flag)
    return {
        "audit": payload,
        "flag_details": flag_details,
        "exports": render_exports(result, settings=settings),
    }


async def run_doctor_checks(
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
    dotenv_path: Path | None = None,
    *,
    workspace: WorkspaceStore | None = None,
    keyring_backend: KeyringBackend | None = None,
    environ: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Verify upstream API reachability, boolean env status, and cache health."""
    cfg, _resolved = build_effective_settings(
        settings,
        workspace=workspace,
        dotenv_path=dotenv_path,
        keyring_backend=keyring_backend,
        environ=environ,
    )
    env_info = inspect_env_status(
        settings,
        dotenv_path=dotenv_path,
        workspace=workspace,
        keyring_backend=keyring_backend,
        environ=environ,
    )
    cache_info = inspect_cache_status(cfg)

    gh_headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": cfg.user_agent,
    }
    if cfg.github_token:
        gh_headers["Authorization"] = f"Bearer {cfg.github_token}"

    eco_params: dict[str, str] = {"repository_url": "https://github.com/pallets/flask"}
    if cfg.ecosystems_mailto:
        eco_params["mailto"] = cfg.ecosystems_mailto

    endpoints: list[tuple[str, str, dict[str, str], dict[str, str] | None]] = [
        (
            "github",
            f"{cfg.github_api_base.rstrip('/')}/rate_limit",
            gh_headers,
            None,
        ),
        (
            "depsdev",
            f"{cfg.depsdev_api_base.rstrip('/')}/projects/github.com%2Fpallets%2Fflask",
            {"Accept": "application/json", "User-Agent": cfg.user_agent},
            None,
        ),
        (
            "ecosystems",
            f"{cfg.ecosystems_api_base.rstrip('/')}/packages/lookup",
            {"Accept": "application/json", "User-Agent": cfg.user_agent},
            eco_params,
        ),
    ]

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=cfg.http_timeout_seconds)
    apis: list[dict[str, Any]] = []
    try:
        for name, url, hdrs, params in endpoints:
            t0 = time.perf_counter()
            try:
                resp = await http_client.get(url, headers=hdrs, params=params)
                latency_ms = int((time.perf_counter() - t0) * 1000)
                ok = 200 <= resp.status_code < 400
                rate_remaining: int | None = None
                rate_limit: int | None = None
                if name == "github" and resp.status_code == 200:
                    try:
                        core = resp.json().get("resources", {}).get("core", {})
                        if isinstance(core.get("remaining"), int):
                            rate_remaining = core["remaining"]
                        if isinstance(core.get("limit"), int):
                            rate_limit = core["limit"]
                    except ValueError:
                        pass
                apis.append(
                    {
                        "name": name,
                        "ok": ok,
                        "status_code": resp.status_code,
                        "latency_ms": latency_ms,
                        "rate_remaining": rate_remaining,
                        "rate_limit": rate_limit,
                        "error": None,
                    }
                )
            except httpx.HTTPError as exc:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                apis.append(
                    {
                        "name": name,
                        "ok": False,
                        "status_code": None,
                        "latency_ms": latency_ms,
                        "rate_remaining": None,
                        "rate_limit": None,
                        "error": type(exc).__name__,
                    }
                )
    finally:
        if owns_client:
            await http_client.aclose()

    return {
        "ok": all(item["ok"] for item in apis),
        "env": env_info,
        "cache": cache_info,
        "apis": apis,
    }
