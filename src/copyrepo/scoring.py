"""Deterministic 0-100 repository scoring rubric (35/30/20/15) and hard filters."""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from copyrepo.models import (
    AuditProfile,
    AuditRequest,
    IntegrationMode,
    PackageMetrics,
    RepoCandidate,
    ScoreBreakdown,
    ScoredRepo,
    SecurityMetrics,
)
from copyrepo.stacks import STACK_ALIASES

HARDWARE_TOPICS: frozenset[str] = frozenset(
    {"arduino", "esp32", "rp2040", "stm32", "usb-hid", "firmware"}
)

_PERMISSIVE_LICENSES = frozenset(
    {
        "MIT",
        "APACHE-2.0",
        "BSD-2-CLAUSE",
        "BSD-3-CLAUSE",
        "ISC",
        "UNLICENSE",
        "0BSD",
        "CC0-1.0",
        "ZLIB",
        "BSL-1.0",
        "WTFPL",
    }
)

_WEAK_COPYLEFT_PREFIXES = ("MPL-", "LGPL-", "EPL-", "CDDL-", "EUPL-")

COMPETING_DOMAINS: frozenset[str] = frozenset(
    {
        "telegram",
        "whatsapp",
        "discord",
        "slack",
        "messenger",
        "instagram",
        "tiktok",
        "twitter",
        "wechat",
        "signal",
        "teams",
        "zoom",
        "meet",
    }
)

_TOS_RISK_RE = re.compile(
    r"\b("
    r"self[\s-]?bot|user[\s-]?bot|fbchat|cookie[\s-]?login|session[\s-]?hijack|"
    r"account[\s-]?automation|bypass[\s-]?captcha|scrape[\s-]?dm|"
    r"undetected|anti[\s-]?cheat\s+bypass|bypass\s+anti[\s-]?cheat|"
    r"humanize\s+input|avoid\s+detection|evade\s+detection"
    r")\b",
    re.IGNORECASE,
)

_UNOFFICIAL_RE = re.compile(
    r"\b(unofficial|reverse[\s-]?engineered|private[\s-]?api|web[\s-]?scraper)\b",
    re.IGNORECASE,
)

_STACK_ALIASES: dict[str, set[str]] = STACK_ALIASES


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _days_since(dt: datetime | None, now: datetime) -> float | None:
    if dt is None:
        return None
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return max(0.0, (now - aware).total_seconds() / 86400.0)


def _age_days(dt: datetime | None, now: datetime) -> int:
    if dt is None:
        return 9999
    aware = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return max(0, (now - aware).days)


def passes_hard_filters(
    repo: RepoCandidate,
    request: AuditRequest,
    *,
    now: datetime | None = None,
    used_stale_fallback: bool = False,
) -> bool:
    """Return True if a repository passes mandatory non-negotiable filters."""
    if repo.disabled:
        return False
    if repo.archived and not request.include_archived:
        return False
    if repo.stars < request.min_stars:
        return False
    if not used_stale_fallback:
        ref_now = _utc_now(now)
        if _age_days(repo.pushed_at, ref_now) > request.max_age_days:
            return False
    return True


def infer_integration_mode(
    repo: RepoCandidate,
    package: PackageMetrics,
    prefer_docker: bool = False,
    profile: AuditProfile = "library",
) -> IntegrationMode:
    """Classify how the repository can be integrated into a target project."""
    topics = {t.lower() for t in repo.topics}
    has_docker = (
        repo.hygiene.has_dockerfile
        or repo.hygiene.has_compose
        or package.ecosystem == "docker"
        or "docker" in topics
    )
    has_firmware = repo.hygiene.has_firmware_markers or bool(topics & HARDWARE_TOPICS)
    has_package = bool(package.package_name) or repo.hygiene.has_package_manifest
    has_cli = repo.hygiene.has_cli_markers or "cli" in topics

    if profile == "hardware" and has_firmware:
        return "Firmware"
    if prefer_docker and has_docker:
        return "Docker"
    if has_package:
        return "Package"
    if has_docker:
        return "Docker"
    if has_firmware:
        return "Firmware"
    if has_cli:
        return "CLI"
    return "Source-Only"


def _stack_matches(
    stack: str | None, repo: RepoCandidate, package: PackageMetrics
) -> bool:
    if not stack:
        return False
    expected = _STACK_ALIASES.get(stack.lower(), {stack.lower()})
    candidates: set[str] = set()
    if repo.language:
        candidates.add(repo.language.lower())
    if package.ecosystem:
        candidates.add(package.ecosystem.lower())
    return bool(expected & candidates)


def _score_maintenance(
    repo: RepoCandidate, package: PackageMetrics, now: datetime
) -> float:
    """Maintenance & freshness score (0-35)."""
    push_days = _days_since(repo.pushed_at, now)
    if push_days is None:
        push_pts = 8.0
    elif push_days <= 30:
        push_pts = 25.0
    elif push_days <= 90:
        push_pts = 21.0
    elif push_days <= 180:
        push_pts = 16.0
    elif push_days <= 365:
        push_pts = 10.0
    elif push_days <= 730:
        push_pts = 4.0
    else:
        push_pts = 0.0

    rel_days = _days_since(package.latest_release_at, now)
    if rel_days is None:
        rel_pts = 3.0 if repo.hygiene.has_ci else 1.5
    elif rel_days <= 180:
        rel_pts = 7.0
    elif rel_days <= 365:
        rel_pts = 4.5
    elif rel_days <= 730:
        rel_pts = 2.0
    else:
        rel_pts = 0.5

    ci_pts = 3.0 if repo.hygiene.has_ci else 0.0
    return round(min(35.0, push_pts + rel_pts + ci_pts), 2)


def _score_adoption(repo: RepoCandidate, package: PackageMetrics) -> float:
    """Daily-usage adoption & traction score (0-30)."""
    dl_norm = min(1.0, math.log10((package.downloads_monthly or 0) + 1) / 7.0)
    dep_norm = min(1.0, math.log10((package.dependent_repos_count or 0) + 1) / 5.0)
    fork_norm = min(1.0, math.log10(max(repo.forks_count, 0) + 1) / 4.0)
    star_norm = min(1.0, math.log10(max(repo.stars, 0) + 1) / 5.0)

    if package.downloads_monthly is not None or package.dependent_repos_count is not None:
        adoption_norm = (
            (0.45 * dl_norm)
            + (0.30 * dep_norm)
            + (0.15 * fork_norm)
            + (0.10 * star_norm)
        )
    else:
        contrib_norm = (
            min(1.0, math.log10(repo.contributors_count + 1) / 2.5)
            if repo.contributors_count is not None
            else 0.30
        )
        watch_norm = (
            min(1.0, math.log10(repo.subscribers_count + 1) / 3.5)
            if repo.subscribers_count is not None
            else 0.30
        )
        adoption_norm = (
            (0.30 * star_norm)
            + (0.30 * fork_norm)
            + (0.25 * contrib_norm)
            + (0.15 * watch_norm)
        )

    return round(min(30.0, max(0.0, adoption_norm * 30.0)), 2)


def _score_integration_fit(
    repo: RepoCandidate,
    package: PackageMetrics,
    mode: IntegrationMode,
    request: AuditRequest,
) -> float:
    """Integration fit score (0-20) with stack match, profile boosts, and prefer_docker."""
    base_by_mode: dict[IntegrationMode, float] = {
        "Package": 13.0,
        "Docker": 12.0,
        "Firmware": 11.0,
        "CLI": 9.0,
        "Source-Only": 4.0,
    }
    pts = base_by_mode[mode]

    has_docker = (
        repo.hygiene.has_dockerfile
        or repo.hygiene.has_compose
        or package.ecosystem == "docker"
        or "docker" in {t.lower() for t in repo.topics}
    )

    if request.profile == "app":
        if repo.has_release_assets:
            pts += 3.0
        if has_docker:
            pts += 2.0

    if request.prefer_docker:
        if mode == "Docker":
            pts += 5.0
        elif has_docker:
            pts += 3.0

    if request.stack is None:
        pts += 3.0
    elif _stack_matches(request.stack, repo, package):
        pts += 5.0

    return round(min(20.0, pts), 2)


def _score_legal_security(
    effective_license: str,
    agpl_flagged: bool,
    security: SecurityMetrics,
    request: AuditRequest,
    flags: list[str],
) -> float:
    """Legal & security score (0-15) with AGPL penalty and OSV/Scorecard signals."""
    if agpl_flagged:
        flags.append("AGPL")
        if not request.allow_agpl:
            return 0.0

    lic_upper = effective_license.upper()
    if lic_upper in _PERMISSIVE_LICENSES:
        lic_pts = 7.0
    elif any(lic_upper.startswith(p) for p in _WEAK_COPYLEFT_PREFIXES):
        lic_pts = 5.0
    elif "GPL" in lic_upper:
        lic_pts = 3.0
    elif lic_upper == "N/A":
        lic_pts = 2.0
        flags.append("NO-LIC")
    else:
        lic_pts = 4.0

    if security.scorecard_score is not None:
        sc_pts = (security.scorecard_score / 10.0) * 6.0
    else:
        sc_pts = 3.0

    if security.osv_total_count is None or security.osv_total_count == 0:
        osv_pts = 2.0
    elif security.osv_total_count <= 2:
        osv_pts = 1.0
        flags.append(f"OSV:{security.osv_total_count}")
    else:
        osv_pts = 0.0
        flags.append(f"OSV:{security.osv_total_count}")

    return round(min(15.0, lic_pts + sc_pts + osv_pts), 2)


def score_candidate(
    target_name: str,
    repo: RepoCandidate,
    security: SecurityMetrics,
    package: PackageMetrics,
    request: AuditRequest,
    now: datetime | None = None,
    queries: list[str] | None = None,
) -> ScoredRepo:
    """Compute deterministic 0-100 score and metadata flags for a single candidate."""
    ref_now = _utc_now(now)
    flags: list[str] = []

    if repo.archived:
        flags.append("ARCHIVED")

    effective_license = (
        repo.license_spdx or security.depsdev_license or "N/A"
    ).strip() or "N/A"
    agpl_flagged = "AGPL" in effective_license.upper()

    mode = infer_integration_mode(
        repo, package, prefer_docker=request.prefer_docker, profile=request.profile
    )

    maintenance = _score_maintenance(repo, package, ref_now)
    adoption = _score_adoption(repo, package)
    integration_fit = _score_integration_fit(repo, package, mode, request)
    legal_security = _score_legal_security(
        effective_license, agpl_flagged, security, request, flags
    )

    penalty = 0.0
    repo_text = (
        f"{repo.full_name} {repo.description or ''} {' '.join(repo.topics)}"
        .lower()
        .replace("_", " ")
    )

    # Domain mismatch penalty
    target_text = f"{target_name} {' '.join(queries or [])}".lower().replace("_", " ")
    active_domains = {
        d for d in COMPETING_DOMAINS if re.search(rf"\b{re.escape(d)}\b", target_text)
    }
    if active_domains:
        foreign_domains = COMPETING_DOMAINS - active_domains
        if any(
            re.search(rf"\b{re.escape(d)}\b", repo_text) for d in foreign_domains
        ) and not any(
            re.search(rf"\b{re.escape(a)}\b", repo_text) for a in active_domains
        ):
            penalty += 25.0
            flags.append("OFF-DOMAIN")

    # Operational risk & anti-ban flags
    if _age_days(repo.pushed_at, ref_now) > 365:
        flags.append("STALE")
        penalty += 15.0

    if _TOS_RISK_RE.search(repo_text):
        flags.append("TOS-RISK")
        penalty += 25.0

    if _UNOFFICIAL_RE.search(repo_text):
        flags.append("UNOFFICIAL")
        penalty += 8.0

    # Suspicious star inflation heuristic
    if repo.stars > 1000 and (
        (repo.forks_count / repo.stars) < 0.02
        or (repo.contributors_count is not None and repo.contributors_count <= 2)
    ):
        flags.append("STAR-ANOMALY")

    raw_total = maintenance + adoption + integration_fit + legal_security - penalty
    total = round(max(0.0, min(100.0, raw_total)), 1)

    return ScoredRepo(
        target_name=target_name,
        repo=repo,
        security=security,
        package=package,
        integration_mode=mode,
        effective_license=effective_license,
        agpl_flagged=agpl_flagged,
        score=ScoreBreakdown(
            maintenance=maintenance,
            adoption=adoption,
            integration_fit=integration_fit,
            legal_security=legal_security,
            total=total,
        ),
        flags=flags,
    )


def rank_candidates(
    scored: list[ScoredRepo],
    top_k: int = 3,
) -> list[ScoredRepo]:
    """Deterministically sort scored repositories and return the top_k entries."""
    ordered = sorted(
        scored,
        key=lambda item: (
            -item.score.total,
            -item.repo.stars,
            item.repo.full_name.lower(),
        ),
    )
    return ordered[: max(1, top_k)]
