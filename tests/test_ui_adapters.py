"""Step 1/5 tests: UI core adapters, CG-02 cache hygiene, 50-entry workspace cap, and local OFL fonts."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import respx

from copyrepo.cache import SQLiteCache
from copyrepo.config import Settings
from copyrepo.models import (
    AuditRequest,
    AuditResult,
    CapabilityTarget,
    PackageMetrics,
    RepoCandidate,
    ScoreBreakdown,
    ScoredRepo,
    SecurityMetrics,
    TargetAuditResult,
)
from copyrepo_ui.core_adapter import (
    compute_assay_geometry,
    enrich_result_for_ui,
    inspect_cache_status,
    inspect_core_capabilities,
    inspect_env_status,
    purge_expired_cache,
    run_doctor_checks,
)
from copyrepo_ui.messages import explain_flag
from copyrepo_ui.workspace import MAX_HISTORY_ENTRIES, WorkspaceStore

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)


def _sample_scored_repo(full_name: str = "trezor/cython-hidapi") -> ScoredRepo:
    return ScoredRepo(
        target_name="usb_hid",
        repo=RepoCandidate(
            full_name=full_name,
            html_url=f"https://github.com/{full_name}",
            description="Python/Cython bindings for USB HID devices",
            language="Python",
            stars=420,
            forks=110,
            pushed_at=NOW,
            license_spdx="MIT",
        ),
        security=SecurityMetrics(scorecard_score=6.4, osv_total_count=0),
        package=PackageMetrics(
            ecosystem="pypi",
            package_name="hidapi",
            downloads_monthly=410_000,
            dependent_repos_count=320,
        ),
        integration_mode="Package",
        effective_license="MIT",
        score=ScoreBreakdown(
            maintenance=31.0,
            adoption=21.5,
            integration_fit=18.0,
            legal_security=12.8,
            total=83.3,
        ),
        flags=["OSV:1", "STALE"],
    )


def _sample_audit_result(slug: str = "trezor/cython-hidapi") -> AuditResult:
    req = AuditRequest(
        targets=[CapabilityTarget(name="usb_hid", queries=["usb hid mouse", "hidapi"])],
        stack="python",
    )
    scored = _sample_scored_repo(slug)
    return AuditResult(
        request=req,
        results=[
            TargetAuditResult(
                target_name="usb_hid",
                queries_used=["usb hid mouse", "hidapi"],
                candidates_evaluated=8,
                top_repos=[scored],
            )
        ],
        markdown="|Target|Repo|\n|---|---|\n|usb_hid|trezor/cython-hidapi|",
    )


def test_core_capabilities_introspection_and_flag_explanations() -> None:
    meta = inspect_core_capabilities()
    assert meta["supports_profile"] is False
    assert meta["supports_community_signals"] is False
    gap_ids = {g["id"] for g in meta["core_gaps"]}
    assert {"CG-01", "CG-02", "CG-03", "CG-04", "CG-05"} <= gap_ids

    profiles = {p["id"]: p for p in meta["profiles"]}
    assert profiles["library"]["enabled"] is True
    assert profiles["hardware"]["enabled"] is False
    assert profiles["hardware"]["badge"] == "v0.4"

    stacks = {s["id"]: s for s in meta["stacks"]}
    assert "scala" in stacks and stacks["scala"]["partial_fit"] is True

    osv_info = explain_flag("OSV:3")
    assert osv_info["severity"] == "critical"
    assert "3" in osv_info["label"]

    star_info = explain_flag("STAR-ANOMALY")
    assert "v0.4" in star_info["label"]


@respx.mock
async def test_env_and_doctor_never_expose_secret_values(tmp_path: Path) -> None:
    secret_token = "ghp_SUPER_SECRET_TOKEN_VALUE_999"
    secret_mail = "private-ops@company.internal"
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text(
        f"GITHUB_TOKEN={secret_token}\nECOSYSTEMS_MAILTO={secret_mail}\n",
        encoding="utf-8",
    )
    settings = Settings(
        github_token=secret_token,
        ecosystems_mailto=secret_mail,
        cache_path=tmp_path / "cache.db",
        http_timeout_seconds=2.0,
    )

    env_status = inspect_env_status(settings, dotenv_path=dotenv_file)
    serialized_env = json.dumps(env_status)
    assert env_status["dotenv_present"] is True
    assert env_status["has_github_token"] is True
    assert env_status["has_ecosystems_mailto"] is True
    assert secret_token not in serialized_env
    assert secret_mail not in serialized_env

    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(
            200, json={"resources": {"core": {"remaining": 4990, "limit": 5000}}}
        )
    )
    respx.get(url__startswith="https://api.deps.dev/v3/projects/").mock(
        return_value=httpx.Response(200, json={"scorecard": {"overallScore": 7.0}})
    )
    respx.get("https://packages.ecosyste.ms/api/v1/packages/lookup").mock(
        return_value=httpx.Response(200, json=[])
    )

    async with httpx.AsyncClient() as client:
        doc = await run_doctor_checks(settings, client=client, dotenv_path=dotenv_file)

    serialized_doc = json.dumps(doc)
    assert doc["ok"] is True
    assert secret_token not in serialized_doc
    assert secret_mail not in serialized_doc
    gh_api = next(a for a in doc["apis"] if a["name"] == "github")
    assert gh_api["rate_remaining"] == 4990


def test_cache_adapter_respects_cg02_and_purges_expired(tmp_path: Path) -> None:
    db_path = tmp_path / "cache.db"
    settings = Settings(cache_path=db_path, cache_ttl_seconds=60)

    # Before DB exists, inspect_cache_status and purge_expired_cache must not create cache.db
    before = inspect_cache_status(settings)
    assert before["exists"] is False
    assert before["clear_all_supported"] is False
    assert before["clear_all_gap_id"] == "CG-02"

    missing_purge = purge_expired_cache(settings)
    assert missing_purge["purged_entries"] == 0
    assert db_path.exists() is False

    with SQLiteCache(db_path, default_ttl_seconds=1, enabled=True) as cache:
        cache.set("k_exp", {"a": 1}, ttl_seconds=1)
        cache.set("k_live", {"b": 2}, ttl_seconds=3600)

    time.sleep(1.1)
    purged = purge_expired_cache(settings)
    assert purged["purged_entries"] == 1
    assert purged["size_bytes"] > 0

    with SQLiteCache(db_path, default_ttl_seconds=60, enabled=True) as cache:
        assert cache.get("k_exp") is None
        assert cache.get("k_live") == {"b": 2}


def test_workspace_store_caps_history_at_50_and_manages_shortlist(tmp_path: Path) -> None:
    store = WorkspaceStore(tmp_path / "ui_workspace.json")

    for idx in range(55):
        res = _sample_audit_result(f"org/repo-{idx}")
        store.record_audit(res)

    history = store.list_history(include_results=True)
    assert len(history) == MAX_HISTORY_ENTRIES == 50
    # Most recent (#54) is first, oldest kept is #5 (#0..#4 discarded)
    assert history[0]["result"]["results"][0]["top_repos"][0]["repo"]["full_name"] == "org/repo-54"
    assert history[-1]["result"]["results"][0]["top_repos"][0]["repo"]["full_name"] == "org/repo-5"

    # Delete one history entry
    first_id = history[0]["id"]
    assert store.delete_history_entry(first_id) is True
    assert store.get_history_entry(first_id) is None

    # Shortlist upsert + note update + removal
    repo = _sample_scored_repo("trezor/cython-hidapi")
    store.upsert_shortlist(repo, note="Elegido para prototipo USB")
    store.upsert_shortlist(repo, note="Confirmado en Windows 11")
    sl = store.list_shortlist()
    assert len(sl) == 1
    assert sl[0]["note"] == "Confirmado en Windows 11"
    assert store.delete_shortlist("trezor/cython-hidapi") is True
    assert store.list_shortlist() == []

    # Defaults persistence
    updated = store.update_defaults({"stack": "rust", "min_stars": 50, "prefer_docker": True})
    assert updated["stack"] == "rust"
    assert store.get_defaults()["min_stars"] == 50


def test_enrich_exports_and_local_ofl_woff2_fonts_present() -> None:
    enriched = enrich_result_for_ui(_sample_audit_result())
    assert "trezor/cython-hidapi" in enriched["exports"]["compact"]
    assert enriched["exports"]["compact_chars"] <= 1800
    assert "OSV:1" in enriched["flag_details"]

    fonts_dir = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "copyrepo_ui"
        / "static"
        / "fonts"
    )
    expected_fonts = (
        "IBMPlexSans-Regular.woff2",
        "IBMPlexSans-Medium.woff2",
        "IBMPlexSans-SemiBold.woff2",
        "IBMPlexMono-Regular.woff2",
        "IBMPlexMono-Medium.woff2",
    )
    for fname in expected_fonts:
        fpath = fonts_dir / fname
        assert fpath.is_file(), f"Missing local font {fname}"
        header = fpath.read_bytes()[:4]
        assert header == b"wOF2", f"Invalid WOFF2 magic bytes in {fname}"

    ofl = fonts_dir / "OFL.txt"
    source_md = fonts_dir / "SOURCE.md"
    assert ofl.is_file() and "SIL OPEN FONT LICENSE" in ofl.read_text(encoding="utf-8").upper()
    assert source_md.is_file() and "github.com/IBM/plex/releases" in source_md.read_text(encoding="utf-8")


def test_assay_bar_geometry_true_scale_and_deduction_overlay() -> None:
    # 1. No deduction: each segment is 1:1 on 0..100, solid ends at final score (81.8)
    clean = ScoreBreakdown(
        maintenance=35.0,
        adoption=20.6,
        integration_fit=18.0,
        legal_security=8.2,
        total=81.8,
    )
    g_clean = compute_assay_geometry(clean)
    assert g_clean["positives_sum"] == 81.8
    assert g_clean["solid_width"] == 81.8
    assert g_clean["penalty_width"] == 0.0
    assert g_clean["solid_segments"] == {
        "maint": 35.0,
        "adopt": 20.6,
        "fit": 18.0,
        "legal": 8.2,
    }
    assert round(sum(g_clean["solid_segments"].values()), 2) == 81.8

    # 2. STALE -15 deduction: positives = 49.2, final = 34.2
    # Solid segments are un-compressed 1:1 up to 34.2; hatched penalty overlays 34.2 -> 49.2
    stale = ScoreBreakdown(
        maintenance=1.5,
        adoption=17.7,
        integration_fit=18.0,
        legal_security=12.0,
        total=34.2,
    )
    g_stale = compute_assay_geometry(stale)
    assert g_stale["positives_sum"] == 49.2
    assert g_stale["solid_width"] == 34.2
    assert g_stale["solid_segments"] == {
        "maint": 1.5,
        "adopt": 17.7,
        "fit": 15.0,
        "legal": 0.0,
    }
    assert round(sum(g_stale["solid_segments"].values()), 2) == 34.2
    assert g_stale["penalty_left"] == 34.2
    assert g_stale["penalty_width"] == 15.0
    assert round(g_stale["penalty_left"] + g_stale["penalty_width"], 2) == 49.2

    # 3. Deduction greater than positives -> solid width 0, hatched covers 0 -> positives_sum
    wiped = ScoreBreakdown(
        maintenance=3.0,
        adoption=5.0,
        integration_fit=4.0,
        legal_security=2.0,
        total=0.0,
    )
    g_wiped = compute_assay_geometry(wiped)
    assert g_wiped["positives_sum"] == 14.0
    assert g_wiped["solid_width"] == 0.0
    assert g_wiped["solid_segments"] == {
        "maint": 0.0,
        "adopt": 0.0,
        "fit": 0.0,
        "legal": 0.0,
    }
    assert g_wiped["penalty_left"] == 0.0
    assert g_wiped["penalty_width"] == 14.0
