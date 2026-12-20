"""FastMCP stdio server entrypoint exposing the deterministic audit_capabilities tool."""

from __future__ import annotations

import logging

from fastmcp import FastMCP

from copyrepo.config import Settings, configure_stderr_logging
from copyrepo.models import AuditProfile, AuditRequest, CapabilityTarget
from copyrepo.pipeline import run_audit
from copyrepo.security import (
    FetchSecurityError,
    format_scan_compact,
    scan_repository_async,
)

_settings = Settings.from_env()
configure_stderr_logging(_settings.log_level)
logger = logging.getLogger("copyrepo.server")

mcp = FastMCP("copyrepo")


@mcp.tool()
async def audit_capabilities(
    targets: list[CapabilityTarget],
    stack: str | None = None,
    profile: AuditProfile = "library",
    allow_agpl: bool = False,
    prefer_docker: bool = False,
    top_k: int = 3,
    min_stars: int | None = None,
    max_age_days: int = 540,
    include_archived: bool = False,
) -> str:
    """Deterministically discover, enrich, score, and rank open-source repos for 1-5 capabilities.

    Returns ONE consolidated Markdown table strictly capped at <= 1,800 chars (<= 450 tokens).
    """
    settings = Settings.from_env()
    configure_stderr_logging(settings.log_level)

    effective_min_stars = min_stars if min_stars is not None else (10 if profile == "hardware" else 20)
    request = AuditRequest(
        targets=targets,
        stack=stack,
        profile=profile,
        allow_agpl=allow_agpl,
        prefer_docker=prefer_docker,
        top_k=top_k,
        min_stars=effective_min_stars,
        max_age_days=max_age_days,
        include_archived=include_archived,
    )
    result = await run_audit(request, settings=settings)
    return result.markdown


@mcp.tool()
async def scan_repository(
    url: str,
    run_defender: bool = False,
    run_guarddog: bool = False,
) -> str:
    """Statically scan a GitHub repo or skill URL for malware/suspicious indicators (zero execution).

    Returns a compact summary strictly capped at <= 1,800 chars.
    """
    settings = Settings.from_env()
    configure_stderr_logging(settings.log_level)
    try:
        report = await scan_repository_async(
            url,
            settings=settings,
            use_defender=run_defender,
            use_guarddog=run_guarddog,
        )
    except FetchSecurityError as exc:
        return f"Scan error: {exc}"
    return format_scan_compact(report, max_chars=settings.max_output_chars)


def main() -> None:
    """Run the FastMCP server over stdio with strict stdout JSON-RPC hygiene."""
    settings = Settings.from_env()
    configure_stderr_logging(settings.log_level)
    mcp.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
