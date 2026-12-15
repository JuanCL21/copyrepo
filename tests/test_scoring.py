"""Unit tests for deterministic scoring rubric, hard filters, AGPL penalty, and Docker boost."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from copyrepo.models import (
    AuditRequest,
    CapabilityTarget,
    PackageMetrics,
    RepoCandidate,
    RepoHygiene,
    SecurityMetrics,
)
from copyrepo.scoring import (
    infer_integration_mode,
    passes_hard_filters,
    rank_candidates,
    score_candidate,
)

NOW = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)


def _make_request(**kwargs: object) -> AuditRequest:
    defaults: dict[str, object] = {
        "targets": [CapabilityTarget(name="pdf", queries=["pdf parser"])],
        "stack": "python",
        "allow_agpl": False,
        "prefer_docker": False,
        "top_k": 3,
        "min_stars": 20,
    }
    defaults.update(kwargs)
    return AuditRequest(**defaults)  # type: ignore[arg-type]


def _make_repo(**kwargs: object) -> RepoCandidate:
    defaults: dict[str, object] = {
        "full_name": "org/lib",
        "html_url": "https://github.com/org/lib",
        "language": "Python",
        "stars": 5000,
        "archived": False,
        "disabled": False,
        "license_spdx": "MIT",
        "pushed_at": NOW - timedelta(days=10),
        "hygiene": RepoHygiene(has_ci=True, has_package_manifest=True),
    }
    defaults.update(kwargs)
    return RepoCandidate(**defaults)  # type: ignore[arg-type]


def test_hard_filters() -> None:
    req = _make_request(min_stars=50, include_archived=False)
    assert passes_hard_filters(_make_repo(stars=100), req) is True
    assert passes_hard_filters(_make_repo(stars=10), req) is False
    assert passes_hard_filters(_make_repo(archived=True), req) is False
    assert passes_hard_filters(_make_repo(disabled=True), req) is False

    req_arch = _make_request(min_stars=50, include_archived=True)
    assert passes_hard_filters(_make_repo(archived=True), req_arch) is True


def test_weights_sum_and_high_quality_repo() -> None:
    req = _make_request()
    repo = _make_repo(stars=100_000, forks=12_000)
    sec = SecurityMetrics(scorecard_score=9.0, osv_total_count=0)
    pkg = PackageMetrics(
        ecosystem="pypi",
        package_name="lib",
        downloads_monthly=15_000_000,
        dependent_repos_count=120_000,
        latest_release_at=NOW - timedelta(days=20),
    )

    scored = score_candidate("pdf", repo, sec, pkg, req, now=NOW)
    assert scored.integration_mode == "Package"
    assert scored.score.maintenance == 35.0
    assert scored.score.adoption == 30.0
    assert scored.score.integration_fit == 18.0
    assert scored.score.legal_security == 14.4
    assert scored.score.total == 97.4
    assert scored.agpl_flagged is False
    assert scored.flags == []


def test_agpl_penalty_and_flagging() -> None:
    repo = _make_repo(license_spdx="AGPL-3.0")
    sec = SecurityMetrics(scorecard_score=8.0, osv_total_count=0)
    pkg = PackageMetrics(ecosystem="pypi", package_name="agpl-lib", downloads_monthly=100_000)

    strict_req = _make_request(allow_agpl=False)
    strict_scored = score_candidate("pdf", repo, sec, pkg, strict_req, now=NOW)
    assert strict_scored.agpl_flagged is True
    assert "AGPL" in strict_scored.flags
    assert strict_scored.score.legal_security == 0.0

    permissive_req = _make_request(allow_agpl=True)
    allowed_scored = score_candidate("pdf", repo, sec, pkg, permissive_req, now=NOW)
    assert allowed_scored.agpl_flagged is True
    assert "AGPL" in allowed_scored.flags
    assert allowed_scored.score.legal_security > 0.0
    assert allowed_scored.score.total > strict_scored.score.total


def test_prefer_docker_mode_and_boost() -> None:
    docker_repo = _make_repo(
        full_name="org/pdf-service",
        hygiene=RepoHygiene(
            has_dockerfile=True, has_compose=True, has_ci=True, has_package_manifest=True
        ),
    )
    pkg = PackageMetrics(ecosystem="pypi", package_name="pdf-service")

    mode_default = infer_integration_mode(docker_repo, pkg, prefer_docker=False)
    mode_docker = infer_integration_mode(docker_repo, pkg, prefer_docker=True)
    assert mode_default == "Package"
    assert mode_docker == "Docker"

    scored_default = score_candidate(
        "pdf", docker_repo, SecurityMetrics(), pkg, _make_request(prefer_docker=False), now=NOW
    )
    scored_docker = score_candidate(
        "pdf", docker_repo, SecurityMetrics(), pkg, _make_request(prefer_docker=True), now=NOW
    )
    assert scored_docker.score.integration_fit > scored_default.score.integration_fit


def test_missing_provider_metrics_degrade_cleanly_and_rank_deterministically() -> None:
    req = _make_request(top_k=2)
    a = score_candidate(
        "pdf",
        _make_repo(full_name="z/repo", stars=1000, license_spdx=None),
        SecurityMetrics(),
        PackageMetrics(),
        req,
        now=NOW,
    )
    b = score_candidate(
        "pdf",
        _make_repo(full_name="a/repo", stars=1000, license_spdx=None),
        SecurityMetrics(),
        PackageMetrics(),
        req,
        now=NOW,
    )
    assert a.effective_license == "N/A"
    assert "NO-LIC" in a.flags
    assert a.score.total == b.score.total

    ranked = rank_candidates([a, b], top_k=2)
    assert [r.repo.full_name for r in ranked] == ["a/repo", "z/repo"]


def test_freshness_hard_filter_and_stale_fallback() -> None:
    req = _make_request(max_age_days=540)
    stale_repo = _make_repo(pushed_at=NOW - timedelta(days=600))
    fresh_repo = _make_repo(pushed_at=NOW - timedelta(days=100))

    assert passes_hard_filters(fresh_repo, req, now=NOW) is True
    assert passes_hard_filters(stale_repo, req, now=NOW) is False
    assert (
        passes_hard_filters(stale_repo, req, now=NOW, used_stale_fallback=True)
        is True
    )


def test_domain_mismatch_and_operational_risk_flags_and_priority() -> None:
    from copyrepo.formatter import _format_compact_flags

    req = _make_request(
        targets=[CapabilityTarget(name="discord_voice", queries=["discord voice bot"])]
    )
    bad_repo = _make_repo(
        full_name="someone/telegram-music-bot",
        description="Unofficial Telegram userbot with cookie login for voice calls",
        pushed_at=NOW - timedelta(days=500),
        license_spdx=None,
    )
    scored = score_candidate(
        "discord_voice",
        bad_repo,
        SecurityMetrics(),
        PackageMetrics(),
        req,
        now=NOW,
        queries=["discord voice bot"],
    )
    assert "OFF-DOMAIN" in scored.flags
    assert "STALE" in scored.flags
    assert "TOS-RISK" in scored.flags
    assert "UNOFFICIAL" in scored.flags
    assert "NO-LIC" in scored.flags
    assert scored.score.total >= 0.0
    # Priority: TOS-RISK, OFF-DOMAIN first (max 2)
    assert _format_compact_flags(scored.flags) == "TOS-RISK,OFF-DOMAIN"

    # Active domain in repo full_name avoids OFF-DOMAIN penalty
    discord_repo = _make_repo(
        full_name="org/discord-telegram-bridge",
        description="Bridge between Discord and Telegram",
        pushed_at=NOW - timedelta(days=10),
    )
    scored_bridge = score_candidate(
        "discord_voice",
        discord_repo,
        SecurityMetrics(),
        PackageMetrics(),
        req,
        now=NOW,
        queries=["discord voice bot"],
    )
    assert "OFF-DOMAIN" not in scored_bridge.flags


def test_multiplatform_repo_not_flagged_off_domain_regression() -> None:
    meet_req = _make_request(
        targets=[CapabilityTarget(name="google_meet", queries=["google meet bot", "vexa"])]
    )
    vexa_repo = _make_repo(
        full_name="Vexa-ai/vexa",
        description="Google Meet, Teams and Zoom bot",
        pushed_at=NOW - timedelta(days=2),
    )
    scored_vexa = score_candidate(
        "google_meet",
        vexa_repo,
        SecurityMetrics(),
        PackageMetrics(),
        meet_req,
        now=NOW,
        queries=["google meet bot", "vexa"],
    )
    assert "OFF-DOMAIN" not in scored_vexa.flags

    discord_req = _make_request(
        targets=[CapabilityTarget(name="discord_voice", queries=["discord voice bot"])]
    )
    tg_repo = _make_repo(
        full_name="org/music-bot",
        description="Telegram voice call music bot",
        pushed_at=NOW - timedelta(days=2),
    )
    neutral_repo = _make_repo(
        full_name="org/music-bot",
        description="Voice call music bot",
        pushed_at=NOW - timedelta(days=2),
    )
    scored_tg = score_candidate(
        "discord_voice",
        tg_repo,
        SecurityMetrics(),
        PackageMetrics(),
        discord_req,
        now=NOW,
        queries=["discord voice bot"],
    )
    scored_neutral = score_candidate(
        "discord_voice",
        neutral_repo,
        SecurityMetrics(),
        PackageMetrics(),
        discord_req,
        now=NOW,
        queries=["discord voice bot"],
    )
    assert "OFF-DOMAIN" in scored_tg.flags
    assert round(scored_neutral.score.total - scored_tg.score.total, 1) == 25.0
