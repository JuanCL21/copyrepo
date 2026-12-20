"""Deterministic static security scanner for GitHub repositories and skills."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import httpx

from copyrepo.config import Settings
from copyrepo.security.engines import (
    run_defender_engine,
    run_guarddog_engine,
    run_yara_engine,
)
from copyrepo.security.fetch import (
    FetchSecurityError,
    download_tarball_bytes,
    pin_commit_sha,
    resolve_scan_root,
    resolve_target_url,
    safe_extract_tarball,
)
from copyrepo.security.models import (
    BinaryArtifact,
    EngineStatus,
    ResolvedTarget,
    ScanFinding,
    ScanReport,
    Severity,
    Verdict,
)
from copyrepo.security.report import (
    build_scan_report,
    format_scan_compact,
    format_scan_human,
    format_scan_json,
)
from copyrepo.security.rules import scan_directory

__all__ = [
    "BinaryArtifact",
    "EngineStatus",
    "FetchSecurityError",
    "ResolvedTarget",
    "ScanFinding",
    "ScanReport",
    "Severity",
    "Verdict",
    "format_scan_compact",
    "format_scan_human",
    "format_scan_json",
    "scan_repository",
    "scan_repository_async",
]


async def scan_repository_async(
    url: str,
    *,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
    use_defender: bool = False,
    use_guarddog: bool = False,
) -> ScanReport:
    """Resolve, pin, fetch into quarantine, scan statically (zero execution), and clean up."""
    cfg = settings or Settings.from_env()
    target = resolve_target_url(url)

    owns_client = client is None
    http_client = client or httpx.AsyncClient(
        timeout=max(cfg.http_timeout_seconds, 20.0),
        follow_redirects=True,
    )
    try:
        sha = await pin_commit_sha(target, cfg, http_client)
        target = target.model_copy(update={"commit_sha": sha})
        tar_bytes = await download_tarball_bytes(target, sha, cfg, http_client)
    finally:
        if owns_client:
            await http_client.aclose()

    with tempfile.TemporaryDirectory(prefix="copyrepo_scan_") as quarantine:
        q_root = Path(quarantine)
        safe_extract_tarball(tar_bytes, q_root, skip_links=True)
        scan_root = resolve_scan_root(q_root, target)

        findings, binaries, skill_domains, files_scanned = await asyncio.to_thread(
            scan_directory, scan_root, repo_owner=target.owner
        )
        engines: list[EngineStatus] = [
            EngineStatus(
                name="copyrepo-static",
                status="ran",
                detail=f"{files_scanned} archivo(s) analizados.",
            )
        ]

        yara_findings, yara_status = await asyncio.to_thread(run_yara_engine, scan_root)
        findings.extend(yara_findings)
        engines.append(yara_status)

        def_findings, def_status = await asyncio.to_thread(
            run_defender_engine, scan_root, enabled=use_defender
        )
        findings.extend(def_findings)
        engines.append(def_status)

        gd_findings, gd_status = await asyncio.to_thread(
            run_guarddog_engine, scan_root, enabled=use_guarddog
        )
        findings.extend(gd_findings)
        engines.append(gd_status)

    return build_scan_report(
        target=target,
        files_scanned=files_scanned,
        findings=findings,
        binaries=binaries,
        skill_domains=skill_domains,
        engines=engines,
    )


def scan_repository(
    url: str,
    *,
    settings: Settings | None = None,
    use_defender: bool = False,
    use_guarddog: bool = False,
) -> ScanReport:
    """Synchronous convenience wrapper around scan_repository_async."""
    return asyncio.run(
        scan_repository_async(
            url,
            settings=settings,
            use_defender=use_defender,
            use_guarddog=use_guarddog,
        )
    )
