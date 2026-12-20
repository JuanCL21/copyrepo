"""CopyRepo v0.3 Golden Evaluation Benchmark (12 targets, offline & live modes).

Usage:
    uv run python evals/benchmark.py --offline
    uv run python evals/benchmark.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from copyrepo.config import Settings
from copyrepo.models import AuditRequest, CapabilityTarget, TargetAuditResult
from copyrepo.pipeline import run_audit


@dataclass(frozen=True)
class GoldenCase:
    name: str
    queries: tuple[str, ...]
    expected_any: tuple[str, ...]
    forbidden_domains: tuple[str, ...]


GOLDEN_SUITE: tuple[GoldenCase, ...] = (
    GoldenCase(
        name="discord_voice",
        queries=("discord.py", "py-cord voice", "discord voice bot"),
        expected_any=("Rapptz/discord.py", "Pycord-Development/pycord"),
        forbidden_domains=("telegram", "whatsapp"),
    ),
    GoldenCase(
        name="google_meet",
        queries=("google meet playwright", "google meet bot", "vexa"),
        expected_any=("Vexa-ai/vexa", "microsoft/playwright-python"),
        forbidden_domains=("telegram", "discord"),
    ),
    GoldenCase(
        name="messenger_dm",
        queries=("meta messenger api python", "whatsapp messenger cloud api", "pywa"),
        expected_any=("david-lev/pywa", "facebook/facebook-python-business-sdk"),
        forbidden_domains=("telegram", "discord"),
    ),
    GoldenCase(
        name="audio_transcription",
        queries=("faster-whisper", "openai whisper", "speech to text python"),
        expected_any=("SYSTRAN/faster-whisper", "openai/whisper"),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="pcm_resample",
        queries=("python-soxr", "soxr audio resample", "scipy audio"),
        expected_any=("dofuuz/python-soxr",),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="http_client",
        queries=("httpx", "aiohttp", "python async http"),
        expected_any=("encode/httpx", "aio-libs/aiohttp"),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="virtual_cam",
        queries=("pyvirtualcam", "obs virtual camera python"),
        expected_any=("letmaik/pyvirtualcam",),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="browser_automation",
        queries=("playwright", "selenium python", "browser automation"),
        expected_any=("microsoft/playwright-python", "SeleniumHQ/selenium"),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="video_download",
        queries=("yt-dlp", "youtube download python"),
        expected_any=("yt-dlp/yt-dlp",),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="pdf_parsing",
        queries=("pdfplumber", "pypdf", "pymupdf"),
        expected_any=("jsvine/pdfplumber", "py-pdf/pypdf", "pymupdf/PyMuPDF"),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="cli_framework",
        queries=("typer", "click python", "rich cli"),
        expected_any=("fastapi/typer", "pallets/click", "Textualize/rich"),
        forbidden_domains=(),
    ),
    GoldenCase(
        name="task_scheduler",
        queries=("apscheduler", "celery python", "task queue"),
        expected_any=("agronholm/apscheduler", "celery/celery"),
        forbidden_domains=(),
    ),
)

# Deterministic offline fixtures: query keyword -> (slug, stars, forks, desc, topics, pkg, dl, deps)
_OFFLINE_REPOS: dict[str, tuple[str, int, int, str, list[str], str, int, int]] = {
    "discord": (
        "Pycord-Development/pycord",
        4600,
        820,
        "Modern Python wrapper for the Discord API with voice support",
        ["discord", "voice", "python"],
        "py-cord",
        2_400_000,
        3_100,
    ),
    "vexa": (
        "Vexa-ai/vexa",
        1800,
        240,
        "Self-hosted Google Meet bot and transcription service",
        ["google-meet", "meeting", "bot"],
        "vexa",
        120_000,
        180,
    ),
    "pywa": (
        "david-lev/pywa",
        950,
        170,
        "Official Meta WhatsApp and Messenger Cloud API wrapper for Python",
        ["whatsapp", "messenger", "meta"],
        "pywa",
        450_000,
        600,
    ),
    "whisper": (
        "SYSTRAN/faster-whisper",
        27500,
        2800,
        "Faster Whisper transcription with CTranslate2",
        ["whisper", "speech-to-text"],
        "faster-whisper",
        24_000_000,
        9_500,
    ),
    "soxr": (
        "dofuuz/python-soxr",
        260,
        35,
        "High quality audio resampling library for Python",
        ["audio", "resample", "soxr"],
        "soxr",
        1_800_000,
        420,
    ),
    "httpx": (
        "encode/httpx",
        14200,
        1100,
        "A next generation HTTP client for Python",
        ["http", "async", "python"],
        "httpx",
        95_000_000,
        85_000,
    ),
    "pyvirtualcam": (
        "letmaik/pyvirtualcam",
        1100,
        160,
        "Send frames to a virtual camera from Python",
        ["virtual-camera", "obs", "video"],
        "pyvirtualcam",
        380_000,
        290,
    ),
    "playwright": (
        "microsoft/playwright-python",
        13500,
        1200,
        "Python version of the Playwright testing and automation library",
        ["playwright", "browser", "automation"],
        "playwright",
        14_000_000,
        19_000,
    ),
    "yt-dlp": (
        "yt-dlp/yt-dlp",
        115000,
        9200,
        "A feature-rich command-line audio/video downloader",
        ["youtube", "video", "downloader"],
        "yt-dlp",
        32_000_000,
        14_000,
    ),
    "pdfplumber": (
        "jsvine/pdfplumber",
        7800,
        790,
        "Plumb a PDF for detailed information about each char, rectangle, and line",
        ["pdf", "parser", "python"],
        "pdfplumber",
        18_000_000,
        12_000,
    ),
    "typer": (
        "fastapi/typer",
        17500,
        900,
        "Typer, build great CLIs. Easy to code. Based on Python type hints.",
        ["cli", "python", "typer"],
        "typer",
        42_000_000,
        31_000,
    ),
    "apscheduler": (
        "agronholm/apscheduler",
        6400,
        950,
        "Task scheduling library for Python",
        ["scheduler", "cron", "tasks"],
        "apscheduler",
        21_000_000,
        15_000,
    ),
}


def _build_offline_transport(now_utc: datetime) -> httpx.MockTransport:
    pushed_iso = (now_utc - timedelta(days=12)).strftime("%Y-%m-%dT%H:%M:%SZ")
    release_iso = (now_utc - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%SZ")

    by_slug = {meta[0].lower(): meta for meta in _OFFLINE_REPOS.values()}
    by_pkg = {meta[5].lower(): meta for meta in _OFFLINE_REPOS.values()}

    def _gh_payload(meta: tuple[str, int, int, str, list[str], str, int, int]) -> dict[str, Any]:
        slug, stars, forks, desc, topics, _pkg, _dl, _deps = meta
        return {
            "full_name": slug,
            "html_url": f"https://github.com/{slug}",
            "description": desc,
            "language": "Python",
            "stargazers_count": stars,
            "forks_count": forks,
            "open_issues_count": 25,
            "archived": False,
            "disabled": False,
            "default_branch": "main",
            "license": {"spdx_id": "MIT"},
            "pushed_at": pushed_iso,
            "created_at": "2021-01-01T00:00:00Z",
            "topics": topics,
        }

    def _handler(request: httpx.Request) -> httpx.Response:
        parsed = urlparse(str(request.url))
        host = parsed.netloc.lower()
        path = parsed.path

        if host == "api.github.com" and path == "/search/repositories":
            q = (parse_qs(parsed.query).get("q") or [""])[0].lower()
            items: list[dict[str, Any]] = []
            for kw, meta in _OFFLINE_REPOS.items():
                if kw in q or meta[5].lower() in q:
                    items.append(_gh_payload(meta))
            return httpx.Response(200, json={"items": items})

        if host == "api.github.com" and path.startswith("/repos/") and path.endswith("/contents"):
            return httpx.Response(
                200, json=[{"name": "pyproject.toml"}, {"name": ".github"}, {"name": "LICENSE"}]
            )

        if host == "api.github.com" and path.startswith("/repos/"):
            slug = path[len("/repos/") :].strip("/").lower()
            meta = by_slug.get(slug)
            if meta:
                return httpx.Response(200, json=_gh_payload(meta))
            return httpx.Response(404)

        if host == "packages.ecosyste.ms" and "/registries/" in path:
            pkg_slug = path.rsplit("/", 1)[-1].lower()
            meta = by_pkg.get(pkg_slug)
            if meta:
                slug, _s, _f, _d, _t, pkg, dl, deps = meta
                return httpx.Response(
                    200,
                    json={
                        "ecosystem": "pypi",
                        "name": pkg,
                        "downloads": dl,
                        "dependent_repos_count": deps,
                        "repository_url": f"https://github.com/{slug}",
                        "latest_release_published_at": release_iso,
                    },
                )
            return httpx.Response(404)

        if host == "packages.ecosyste.ms" and path.endswith("/packages/lookup"):
            repo_url = (parse_qs(parsed.query).get("repository_url") or [""])[0]
            slug = repo_url.replace("https://github.com/", "").strip("/").lower()
            meta = by_slug.get(slug)
            if meta:
                _slug, _s, _f, _d, _t, pkg, dl, deps = meta
                return httpx.Response(
                    200,
                    json=[
                        {
                            "ecosystem": "pypi",
                            "name": pkg,
                            "downloads": dl,
                            "dependent_repos_count": deps,
                            "latest_release_published_at": release_iso,
                        }
                    ],
                )
            return httpx.Response(404)

        if host == "api.deps.dev":
            if "/projects/" in path:
                return httpx.Response(
                    200, json={"scorecard": {"overallScore": 7.5}, "license": "MIT"}
                )
            return httpx.Response(404)

        return httpx.Response(404)

    return httpx.MockTransport(_handler)


def compute_scorecard(
    suite: tuple[GoldenCase, ...],
    results_by_name: dict[str, TargetAuditResult],
    now_utc: datetime,
) -> dict[str, Any]:
    total_targets = len(suite)
    hits = 0
    total_returned = 0
    fresh_returned = 0
    noise_returned = 0
    per_target: list[dict[str, Any]] = []

    for case in suite:
        res = results_by_name.get(case.name)
        top_repos = res.top_repos[:3] if res else []
        expected_lower = {slug.lower() for slug in case.expected_any}
        returned_slugs = [item.repo.full_name for item in top_repos]
        hit = any(slug.lower() in expected_lower for slug in returned_slugs)
        if hit:
            hits += 1

        for item in top_repos:
            total_returned += 1
            if item.repo.pushed_at is not None:
                pushed = (
                    item.repo.pushed_at.replace(tzinfo=timezone.utc)
                    if item.repo.pushed_at.tzinfo is None
                    else item.repo.pushed_at.astimezone(timezone.utc)
                )
                age_days = max(0, (now_utc - pushed).days)
            else:
                age_days = 9999

            if age_days <= 365:
                fresh_returned += 1

            repo_text = (
                f"{item.repo.full_name} {item.repo.description or ''} "
                f"{' '.join(item.repo.topics)}"
            ).lower().replace("_", " ")
            has_forbidden = any(
                re.search(rf"\b{re.escape(dom)}\b", repo_text)
                for dom in case.forbidden_domains
            )
            if age_days > 540 or "OFF-DOMAIN" in item.flags or has_forbidden:
                noise_returned += 1

        per_target.append(
            {
                "target": case.name,
                "hit": hit,
                "top3": returned_slugs,
            }
        )

    hit_rate = (hits / total_targets * 100.0) if total_targets else 0.0
    freshness_rate = (fresh_returned / total_returned * 100.0) if total_returned else 0.0
    noise_rate = (noise_returned / total_returned * 100.0) if total_returned else 0.0

    return {
        "total_targets": total_targets,
        "hits": hits,
        "total_returned": total_returned,
        "hit_at_3_pct": round(hit_rate, 1),
        "freshness_pct": round(freshness_rate, 1),
        "noise_zombie_pct": round(noise_rate, 1),
        "per_target": per_target,
    }


async def run_benchmark(*, offline: bool = False) -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    base_settings = Settings.from_env()

    if not offline and not base_settings.github_token:
        sys.stdout.write("WARNING: GITHUB_TOKEN unset (60 req/hr limit)\n")

    results_by_name: dict[str, TargetAuditResult] = {}

    if offline:
        with tempfile.TemporaryDirectory(prefix="copyrepo_bench_") as tmpdir:
            settings = base_settings.model_copy(
                update={"cache_path": Path(tmpdir) / "bench_cache.db"}
            )
            transport = _build_offline_transport(now_utc)
            async with httpx.AsyncClient(transport=transport) as client:
                for i in range(0, len(GOLDEN_SUITE), 4):
                    batch = GOLDEN_SUITE[i : i + 4]
                    req = AuditRequest(
                        targets=[
                            CapabilityTarget(name=c.name, queries=list(c.queries))
                            for c in batch
                        ],
                        stack="python",
                        top_k=3,
                        max_age_days=540,
                    )
                    res = await run_audit(req, settings=settings, client=client, now=now_utc)
                    for t_res in res.results:
                        results_by_name[t_res.target_name] = t_res
    else:
        for i in range(0, len(GOLDEN_SUITE), 4):
            batch = GOLDEN_SUITE[i : i + 4]
            req = AuditRequest(
                targets=[
                    CapabilityTarget(name=c.name, queries=list(c.queries))
                    for c in batch
                ],
                stack="python",
                top_k=3,
                max_age_days=540,
            )
            res = await run_audit(req, settings=base_settings, now=now_utc)
            for t_res in res.results:
                results_by_name[t_res.target_name] = t_res

    return compute_scorecard(GOLDEN_SUITE, results_by_name, now_utc)


def _check_tos_risk_evasion_guard(now_utc: datetime) -> bool:
    """Verify detection-evasion / anti-cheat repos receive TOS-RISK flag."""
    from copyrepo.models import PackageMetrics, RepoCandidate, SecurityMetrics
    from copyrepo.scoring import score_candidate

    req = AuditRequest(
        targets=[CapabilityTarget(name="input_auto", queries=["mouse automation"])],
        stack="python",
    )
    repo = RepoCandidate(
        full_name="demo/undetected-macro",
        html_url="https://github.com/demo/undetected-macro",
        description="Undetected anti-cheat bypass that humanize input to avoid detection",
        language="Python",
        stars=500,
        forks=50,
        pushed_at=now_utc - timedelta(days=5),
    )
    scored = score_candidate("input_auto", repo, SecurityMetrics(), PackageMetrics(), req, now=now_utc)
    return "TOS-RISK" in scored.flags


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CopyRepo v0.4 Effectiveness Benchmark")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run against deterministic mocked fixtures (zero network calls).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit raw JSON scorecard.",
    )
    args = parser.parse_args(argv)

    scorecard = asyncio.run(run_benchmark(offline=args.offline))
    tos_ok = _check_tos_risk_evasion_guard(datetime.now(timezone.utc))
    scorecard["tos_risk_evasion_guard"] = tos_ok
    if args.json:
        sys.stdout.write(json.dumps(scorecard, indent=2) + "\n")
        return 0 if tos_ok else 1

    mode_label = "OFFLINE" if args.offline else "LIVE"
    lines = [
        f"CopyRepo v0.4 Benchmark ({mode_label})",
        f"- Hit@3: {scorecard['hit_at_3_pct']:.1f}% ({scorecard['hits']}/{scorecard['total_targets']})",
        f"- Freshness Rate (<=365d): {scorecard['freshness_pct']:.1f}%",
        f"- Noise / Zombie Rate: {scorecard['noise_zombie_pct']:.1f}% (target: < 5.0%)",
        f"- TOS-RISK Evasion Guard: {'PASS' if tos_ok else 'FAIL'}",
        "",
        "|Target|Hit@3|Top-3|",
        "|---|---|---|",
    ]
    for row in scorecard["per_target"]:
        mark = "PASS" if row["hit"] else "MISS"
        slugs = ", ".join(row["top3"]) if row["top3"] else "(none)"
        lines.append(f"|{row['target']}|{mark}|{slugs}|")

    sys.stdout.write("\n".join(lines) + "\n")
    return 0 if tos_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
