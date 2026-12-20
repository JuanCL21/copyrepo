"""Standalone CopyRepo CLI with audit, connect, and doctor subcommands."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import re
import shutil
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from copyrepo.cache import SQLiteCache
from copyrepo.config import Settings, configure_stderr_logging, project_root
from copyrepo.formatter import (
    format_audit_markdown,
    format_human_markdown,
    format_json_output,
    format_prompt_output,
)
from copyrepo.models import AuditRequest, CapabilityTarget
from copyrepo.pipeline import run_audit
from copyrepo.security import (
    FetchSecurityError,
    format_scan_compact,
    format_scan_human,
    format_scan_json,
    scan_repository_async,
)

CLIENTS = ("antigravity", "claude-code", "claude-desktop", "codex", "generic", "all")


def parse_target_spec(spec: str) -> CapabilityTarget:
    """Parse a CLI target specification of the form 'name:q1,q2' into CapabilityTarget."""
    raw = spec.strip()
    if not raw:
        raise ValueError("Target specification cannot be empty.")

    if ":" in raw:
        name_part, queries_part = raw.split(":", 1)
        name = name_part.strip()
        queries = [q.strip() for q in queries_part.split(",") if q.strip()]
    else:
        name = raw.split()[0][:24]
        queries = [raw]

    if not name or not queries:
        raise ValueError(
            f"Invalid --target {spec!r}. Expected format 'name:query1,query2'."
        )
    return CapabilityTarget(name=name, queries=queries)


def _resolve_runtime() -> tuple[str, Path]:
    uv_path = shutil.which("uv") or "uv"
    return uv_path, project_root()


def _mcp_server_entry(uv_path: str, proj_dir: Path) -> dict[str, Any]:
    return {
        "command": uv_path,
        "args": ["--directory", str(proj_dir), "run", "copyrepo-mcp"],
    }


def _client_config_path(client: str) -> Path | None:
    home = Path.home()
    if client == "antigravity":
        return home / ".gemini" / "antigravity" / "mcp_config.json"
    if client == "claude-desktop":
        if platform.system() == "Darwin":
            return (
                home
                / "Library"
                / "Application Support"
                / "Claude"
                / "claude_desktop_config.json"
            )
        return home / ".config" / "Claude" / "claude_desktop_config.json"
    if client == "claude-code":
        return Path.cwd() / ".mcp.json"
    if client == "codex":
        return home / ".codex" / "config.toml"
    return None


def _render_toml_section(uv_path: str, proj_dir: Path) -> str:
    args_list = json.dumps(["--directory", str(proj_dir), "run", "copyrepo-mcp"])
    return (
        "[mcp_servers.copyrepo]\n"
        f"command = {json.dumps(uv_path)}\n"
        f"args = {args_list}\n"
    )


def render_connect_snippet(client: str, uv_path: str, proj_dir: Path) -> str:
    """Build copy-paste-ready MCP connection snippet(s) for the requested client."""
    entry = _mcp_server_entry(uv_path, proj_dir)
    json_payload = json.dumps({"mcpServers": {"copyrepo": entry}}, indent=2)

    if client == "all":
        sections = [
            render_connect_snippet(c, uv_path, proj_dir)
            for c in ("antigravity", "claude-code", "claude-desktop", "codex", "generic")
        ]
        return "\n\n".join(sections)

    if client in ("antigravity", "claude-desktop", "generic"):
        target = _client_config_path(client)
        hint = f"# Config file: {target}\n" if target else "# Generic MCP JSON config:\n"
        return f"## {client}\n{hint}{json_payload}"

    if client == "claude-code":
        cli_cmd = (
            f"claude mcp add copyrepo -- {uv_path} "
            f"--directory {proj_dir} run copyrepo-mcp"
        )
        return (
            "## claude-code\n"
            f"# CLI command:\n{cli_cmd}\n\n"
            f"# Or project .mcp.json:\n{json_payload}"
        )

    if client == "codex":
        cli_cmd = (
            f"codex mcp add copyrepo -- {uv_path} "
            f"--directory {proj_dir} run copyrepo-mcp"
        )
        toml_block = _render_toml_section(uv_path, proj_dir)
        return (
            "## codex\n"
            f"# CLI command:\n{cli_cmd}\n\n"
            f"# Or ~/.codex/config.toml:\n{toml_block.rstrip()}"
        )

    raise ValueError(f"Unsupported client: {client}")


def _install_json_mcp_config(path: Path, entry: dict[str, Any]) -> Path | None:
    """Safely merge mcpServers.copyrepo into a JSON config file with .bak backup."""
    backup: Path | None = None
    data: dict[str, Any] = {}
    if path.exists():
        backup = path.with_suffix(path.suffix + ".bak")
        shutil.copy2(path, backup)
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError(f"Expected JSON object in {path}")
            data = parsed

    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers
    servers["copyrepo"] = entry

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return backup


def _install_codex_toml_config(path: Path, toml_block: str) -> Path | None:
    """Safely upsert [mcp_servers.copyrepo] in ~/.codex/config.toml with .bak backup."""
    backup: Path | None = None
    existing = ""
    if path.exists():
        backup = path.with_suffix(path.suffix + ".bak")
        shutil.copy2(path, backup)
        existing = path.read_text(encoding="utf-8")

    pattern = re.compile(
        r"(?ms)^\[mcp_servers\.copyrepo\]\s*\n.*?(?=^\[|\Z)"
    )
    if pattern.search(existing):
        updated = pattern.sub(toml_block + "\n", existing, count=1)
    else:
        sep = "\n\n" if existing.strip() else ""
        updated = existing.rstrip() + sep + toml_block

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated.rstrip() + "\n", encoding="utf-8")
    return backup


def _run_connect(client: str, install: bool) -> int:
    uv_path, proj_dir = _resolve_runtime()
    snippet = render_connect_snippet(client, uv_path, proj_dir)
    sys.stdout.write(snippet + "\n")

    if not install:
        return 0

    targets = (
        ["antigravity", "claude-code", "claude-desktop", "codex"]
        if client == "all"
        else [client]
    )
    entry = _mcp_server_entry(uv_path, proj_dir)
    toml_block = _render_toml_section(uv_path, proj_dir)

    for target_client in targets:
        cfg_path = _client_config_path(target_client)
        if cfg_path is None:
            sys.stderr.write(f"Skipped install for {target_client} (no fixed config path).\n")
            continue
        if target_client == "codex":
            backup = _install_codex_toml_config(cfg_path, toml_block)
        else:
            backup = _install_json_mcp_config(cfg_path, entry)
        bak_note = f" (backup: {backup})" if backup else ""
        sys.stdout.write(f"Installed {target_client} config -> {cfg_path}{bak_note}\n")
    return 0


async def _run_doctor(settings: Settings) -> int:
    uv_path = shutil.which("uv")
    proj_dir = project_root()
    dotenv_path = proj_dir / ".env"

    lines: list[str] = ["CopyRepo Doctor"]
    ok_all = True

    lines.append(f"- uv: {uv_path or 'MISSING'}")
    if not uv_path:
        ok_all = False

    lines.append(f"- project_root: {proj_dir}")
    lines.append(f"- .env: {'present' if dotenv_path.is_file() else 'not found'} ({dotenv_path})")
    lines.append(f"- GITHUB_TOKEN: {'set' if settings.github_token else 'unset (unauthenticated rate limits)'}")
    lines.append(f"- ECOSYSTEMS_MAILTO: {'set' if settings.ecosystems_mailto else 'unset'}")

    # Cache writability check
    with SQLiteCache(settings.cache_path, default_ttl_seconds=60, enabled=True) as cache:
        probe_key = "__copyrepo_doctor_probe__"
        cache_ok = cache.available and cache.set(probe_key, {"ok": True}, ttl_seconds=60)
        if cache_ok:
            cache.delete(probe_key)
        mode = cache.journal_mode() or "unavailable"
        lines.append(f"- cache: {'OK' if cache_ok else 'FAIL'} ({settings.cache_path}, mode={mode})")
        if not cache_ok:
            ok_all = False

    # Live API reachability checks
    headers_gh = {
        "Accept": "application/vnd.github+json",
        "User-Agent": settings.user_agent,
    }
    if settings.github_token:
        headers_gh["Authorization"] = f"Bearer {settings.github_token}"

    eco_params = {"repository_url": "https://github.com/pallets/flask"}
    if settings.ecosystems_mailto:
        eco_params["mailto"] = settings.ecosystems_mailto

    checks = [
        ("github", f"{settings.github_api_base.rstrip('/')}/rate_limit", headers_gh, None),
        (
            "deps.dev",
            f"{settings.depsdev_api_base.rstrip('/')}/projects/github.com%2Fpallets%2Fflask",
            {"Accept": "application/json", "User-Agent": settings.user_agent},
            None,
        ),
        (
            "ecosyste.ms",
            f"{settings.ecosystems_api_base.rstrip('/')}/packages/lookup",
            {"Accept": "application/json", "User-Agent": settings.user_agent},
            eco_params,
        ),
    ]

    async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
        for name, url, hdrs, params in checks:
            t0 = time.perf_counter()
            try:
                resp = await client.get(url, headers=hdrs, params=params)
                ms = int((time.perf_counter() - t0) * 1000)
                extra = ""
                if name == "github" and resp.status_code == 200:
                    core = resp.json().get("resources", {}).get("core", {})
                    rem = core.get("remaining")
                    lim = core.get("limit")
                    if rem is not None and lim is not None:
                        extra = f", core={rem}/{lim}"
                status_ok = 200 <= resp.status_code < 400
                if not status_ok:
                    ok_all = False
                lines.append(f"- api/{name}: {'OK' if status_ok else 'FAIL'} (HTTP {resp.status_code}, {ms}ms{extra})")
            except httpx.HTTPError as exc:
                ms = int((time.perf_counter() - t0) * 1000)
                ok_all = False
                lines.append(f"- api/{name}: FAIL ({type(exc).__name__}, {ms}ms)")

    sys.stdout.write("\n".join(lines) + "\n")
    return 0 if ok_all else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="copyrepo",
        description="CopyRepo: Deterministic open-source repository discovery and health auditor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # audit subcommand
    audit_p = sub.add_parser(
        "audit",
        help="Run a deterministic multi-target open-source repository audit.",
    )
    audit_p.add_argument(
        "--target",
        action="append",
        required=True,
        metavar="NAME:Q1,Q2",
        help="Capability target with 1-3 comma-separated queries (repeatable, 1-5 targets).",
    )
    audit_p.add_argument(
        "--stack",
        default=None,
        help="Target language or stack (e.g., python, typescript, go, rust).",
    )
    audit_p.add_argument(
        "--profile",
        choices=("library", "app", "hardware"),
        default="library",
        help="Domain scoring profile (default: library).",
    )
    audit_p.add_argument(
        "--allow-agpl",
        action="store_true",
        help="Do not penalize AGPL-licensed repositories.",
    )
    audit_p.add_argument(
        "--prefer-docker",
        action="store_true",
        help="Prefer and boost repositories with Docker/Compose support.",
    )
    audit_p.add_argument(
        "--top-k",
        type=int,
        default=3,
        help="Top recommendations per target (1-5, default: 3).",
    )
    audit_p.add_argument(
        "--min-stars",
        type=int,
        default=None,
        help="Minimum GitHub stars filter (default: 10 for hardware, 20 otherwise).",
    )
    audit_p.add_argument(
        "--max-age-days",
        type=int,
        default=540,
        help="Maximum days since last push before filtering/fallback (default: 540).",
    )
    audit_p.add_argument(
        "--include-archived",
        action="store_true",
        help="Include archived repositories.",
    )
    audit_p.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass SQLite cache for this run.",
    )
    audit_p.add_argument(
        "--format",
        choices=("compact", "prompt", "human", "json"),
        default="compact",
        help="Output format (default: compact).",
    )
    audit_p.add_argument(
        "--out",
        default=None,
        help="Optional file path to write output instead of stdout.",
    )

    # connect subcommand
    connect_p = sub.add_parser(
        "connect",
        help="Generate (or opt-in install) MCP client config for CopyRepo.",
    )
    connect_p.add_argument(
        "client",
        choices=CLIENTS,
        help="Target MCP client.",
    )
    connect_p.add_argument(
        "--install",
        action="store_true",
        help="Safely merge CopyRepo into the client's config file (creates .bak backup).",
    )

    # doctor subcommand
    sub.add_parser(
        "doctor",
        help="Verify uv path, .env/tokens, SQLite cache, and upstream API reachability.",
    )

    # scan subcommand
    scan_p = sub.add_parser(
        "scan",
        help="Statically scan a GitHub repository or skill for suspicious/malware indicators (zero execution).",
    )
    scan_p.add_argument(
        "url",
        help="GitHub repo/path URL, owner/repo shorthand, or skills.sh URL.",
    )
    scan_p.add_argument(
        "--format",
        choices=("human", "json", "compact"),
        default="human",
        help="Output format (default: human).",
    )
    scan_p.add_argument(
        "--defender",
        action="store_true",
        help="Run Microsoft Defender on the quarantine folder (Windows only, opt-in).",
    )
    scan_p.add_argument(
        "--guarddog",
        action="store_true",
        help="Run GuardDog via Docker on the quarantine folder (opt-in).",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    settings = Settings.from_env()
    configure_stderr_logging(settings.log_level)

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "connect":
        return _run_connect(args.client, install=args.install)

    if args.command == "doctor":
        return asyncio.run(_run_doctor(settings))

    if args.command == "scan":
        try:
            report = asyncio.run(
                scan_repository_async(
                    args.url,
                    settings=settings,
                    use_defender=args.defender,
                    use_guarddog=args.guarddog,
                )
            )
        except FetchSecurityError as exc:
            sys.stderr.write(f"Error: {exc}\n")
            return 2
        if args.format == "json":
            output = format_scan_json(report)
        elif args.format == "compact":
            output = format_scan_compact(report, max_chars=settings.max_output_chars)
        else:
            output = format_scan_human(report)
        sys.stdout.write(output + "\n")
        return 0

    # audit subcommand
    try:
        targets = [parse_target_spec(spec) for spec in args.target]
        effective_min_stars = (
            args.min_stars
            if args.min_stars is not None
            else (10 if args.profile == "hardware" else 20)
        )
        request = AuditRequest(
            targets=targets,
            stack=args.stack,
            profile=args.profile,
            allow_agpl=args.allow_agpl,
            prefer_docker=args.prefer_docker,
            top_k=args.top_k,
            min_stars=effective_min_stars,
            max_age_days=args.max_age_days,
            include_archived=args.include_archived,
            use_cache=not args.no_cache,
        )
    except (ValueError, ValidationError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 2

    result = asyncio.run(run_audit(request, settings=settings))
    if args.format == "compact":
        output = format_audit_markdown(result, max_chars=settings.max_output_chars)
    elif args.format == "prompt":
        output = format_prompt_output(result, max_chars=settings.max_output_chars)
    elif args.format == "human":
        output = format_human_markdown(result)
    else:
        output = format_json_output(result)

    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output + "\n", encoding="utf-8")
    else:
        sys.stdout.write(output + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
