"""End-to-end mocked pipeline, formatter regression, dotenv, and CLI connect tests."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import respx

from copyrepo.cli import (
    _install_codex_toml_config,
    _install_json_mcp_config,
    render_connect_snippet,
)
from copyrepo.config import Settings, load_dotenv_file
from copyrepo.formatter import (
    format_audit_markdown,
    format_human_markdown,
    format_prompt_output,
)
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
from copyrepo.pipeline import run_audit

NOW = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)


def _gh_item(full_name: str, stars: int, lic: str = "MIT") -> dict[str, object]:
    return {
        "full_name": full_name,
        "html_url": f"https://github.com/{full_name}",
        "description": "Test repo description",
        "language": "Python",
        "stargazers_count": stars,
        "forks_count": 100,
        "open_issues_count": 5,
        "archived": False,
        "disabled": False,
        "default_branch": "main",
        "license": {"spdx_id": lic},
        "pushed_at": "2026-12-01T00:00:00Z",
        "created_at": "2022-01-01T00:00:00Z",
        "topics": ["python"],
    }


@respx.mock
async def test_multi_target_pipeline_and_caching(tmp_path: Path) -> None:
    settings = Settings(cache_path=tmp_path / "cache.db", max_concurrency=4)

    search_route = respx.get("https://api.github.com/search/repositories").mock(
        side_effect=lambda req: httpx.Response(
            200,
            json={
                "items": (
                    [_gh_item("py-pdf/pypdf", 9000, "BSD-3-Clause")]
                    if "pdf" in str(req.url)
                    else [_gh_item("encode/httpx", 14000, "BSD-3-Clause")]
                )
            },
        )
    )
    respx.get("https://api.github.com/repos/py-pdf/pypdf/contents").mock(
        return_value=httpx.Response(
            200, json=[{"name": "pyproject.toml"}, {"name": ".github"}]
        )
    )
    respx.get("https://api.github.com/repos/encode/httpx/contents").mock(
        return_value=httpx.Response(
            200, json=[{"name": "pyproject.toml"}, {"name": ".github"}]
        )
    )
    respx.get(url__startswith="https://packages.ecosyste.ms/api/v1/registries/").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://packages.ecosyste.ms/api/v1/packages/lookup").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "ecosystem": "pypi",
                    "name": "pkg",
                    "downloads": 5_000_000,
                    "latest_release_published_at": "2026-11-20T00:00:00Z",
                }
            ],
        )
    )
    respx.get(url__startswith="https://api.deps.dev/v3/projects/").mock(
        return_value=httpx.Response(200, json={"scorecard": {"overallScore": 8.2}})
    )
    respx.get(url__startswith="https://api.deps.dev/v3/systems/").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/contributors(\?.*)?$").mock(
        return_value=httpx.Response(200, json=[{"login": "a"}, {"login": "b"}, {"login": "c"}])
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/[^/]+/[^/]+$").mock(
        return_value=httpx.Response(200, json={"full_name": "py-pdf/pypdf", "html_url": "https://github.com/py-pdf/pypdf", "subscribers_count": 100})
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/releases/latest$").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://api.scorecard.dev/projects/").mock(
        return_value=httpx.Response(404)
    )

    request = AuditRequest(
        targets=[
            CapabilityTarget(name="pdf", queries=["pdf parser"]),
            CapabilityTarget(name="http", queries=["async http client"]),
        ],
        stack="python",
        top_k=2,
    )

    result = await run_audit(request, settings=settings, now=NOW)
    assert len(result.results) == 2
    assert result.warnings == []
    assert "py-pdf/pypdf" in result.markdown
    assert "encode/httpx" in result.markdown
    assert len(result.markdown) <= 1800
    assert search_route.call_count == 2

    # Second run with same request should be served entirely from cache.
    result_cached = await run_audit(request, settings=settings, now=NOW)
    assert result_cached.markdown == result.markdown
    assert search_route.call_count == 2

    # Verify prompt and human formatters.
    prompt_out = format_prompt_output(result, max_chars=1800, now=NOW)
    assert len(prompt_out) <= 1800
    assert "py-pdf/pypdf" in prompt_out

    human_out = format_human_markdown(result, now=NOW)
    assert "https://github.com/py-pdf/pypdf" in human_out
    assert "Test repo description" in human_out


@respx.mock
async def test_graceful_degradation_on_provider_outages(tmp_path: Path) -> None:
    settings = Settings(cache_path=tmp_path / "cache.db")

    respx.get("https://api.github.com/search/repositories").mock(
        return_value=httpx.Response(
            200, json={"items": [_gh_item("org/agpl-pdf", 4000, "AGPL-3.0")]}
        )
    )
    respx.get("https://api.github.com/repos/org/agpl-pdf/contents").mock(
        return_value=httpx.Response(200, json=[{"name": "Dockerfile"}])
    )
    respx.get(url__startswith="https://packages.ecosyste.ms/api/v1/registries/").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://packages.ecosyste.ms/api/v1/packages/lookup").mock(
        return_value=httpx.Response(429)
    )
    respx.get(url__startswith="https://api.deps.dev/v3/projects/").mock(
        side_effect=httpx.ReadTimeout("timeout")
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/contributors(\?.*)?$").mock(
        return_value=httpx.Response(200, json=[{"login": "a"}])
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/[^/]+/[^/]+$").mock(
        return_value=httpx.Response(200, json={"full_name": "org/agpl-pdf", "html_url": "https://github.com/org/agpl-pdf", "subscribers_count": 20})
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/releases/latest$").mock(
        return_value=httpx.Response(404)
    )

    request = AuditRequest(
        targets=[CapabilityTarget(name="pdf", queries=["pdf"])],
        prefer_docker=True,
        allow_agpl=False,
    )
    result = await run_audit(request, settings=settings, now=NOW)
    assert len(result.results[0].top_repos) == 1
    top = result.results[0].top_repos[0]
    assert top.integration_mode == "Docker"
    assert top.agpl_flagged is True
    assert "ecosystems:rate_limited(429)" in result.warnings
    assert "depsdev:timeout" in result.warnings
    assert "Warn:" in result.markdown
    assert "N/A" in result.markdown
    assert len(result.markdown) <= 1800


def test_formatter_never_truncates_repo_slugs_regression() -> None:
    """Regression test: owner/repo slugs must NEVER be truncated even under tight budget."""
    targets = [
        CapabilityTarget(name=f"cap-{i}-long", queries=[f"q{i}"])
        for i in range(1, 6)
    ]
    req = AuditRequest(targets=targets, top_k=5)

    expected_top_slugs: list[str] = []
    target_results: list[TargetAuditResult] = []
    for t in targets:
        repos = []
        for rank in range(5):
            slug = f"very-long-org-name-{rank}/super-long-repository-slug-{t.name}"
            if rank == 0:
                expected_top_slugs.append(slug)
            repos.append(
                ScoredRepo(
                    target_name=t.name,
                    repo=RepoCandidate(
                        full_name=slug,
                        html_url=f"https://github.com/{slug}",
                        stars=10000 - rank * 100,
                        pushed_at=NOW,
                    ),
                    security=SecurityMetrics(scorecard_score=7.5, osv_total_count=1),
                    package=PackageMetrics(
                        ecosystem="pypi", package_name="pkg", downloads_monthly=2_500_000
                    ),
                    integration_mode="Package",
                    effective_license="Apache-2.0",
                    score=ScoreBreakdown(
                        maintenance=30.0,
                        adoption=25.0,
                        integration_fit=18.0,
                        legal_security=12.0,
                        total=85.0 - rank,
                    ),
                    flags=["OSV:1"],
                )
            )
        target_results.append(
            TargetAuditResult(
                target_name=t.name,
                queries_used=t.queries,
                candidates_evaluated=10,
                top_repos=repos,
            )
        )

    audit_result = AuditResult(
        request=req,
        results=target_results,
        warnings=["depsdev:timeout", "ecosystems:rate_limited(429)"],
    )
    rendered = format_audit_markdown(audit_result, max_chars=1800, now=NOW)
    assert len(rendered) <= 1800

    # Every top-1 repo slug must appear intact without ellipsis truncation.
    for slug in expected_top_slugs:
        assert f"|{slug}|" in rendered

    # No Repo cell in any rendered data row may contain an ellipsis.
    for line in rendered.splitlines():
        if line.startswith("|") and not line.startswith("|Target|") and not line.startswith("|---"):
            cells = line.split("|")
            repo_cell = cells[2]
            assert "…" not in repo_cell


def test_stdlib_dotenv_loader_respects_existing_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "GITHUB_TOKEN=from-dotenv\n"
        "ECOSYSTEMS_MAILTO='dev@example.com'\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GITHUB_TOKEN", "from-explicit-env")
    monkeypatch.delenv("ECOSYSTEMS_MAILTO", raising=False)

    load_dotenv_file(env_file)
    assert os.environ["GITHUB_TOKEN"] == "from-explicit-env"
    assert os.environ["ECOSYSTEMS_MAILTO"] == "dev@example.com"


def test_connect_snippets_and_safe_install_merge(tmp_path: Path) -> None:
    proj = tmp_path / "copyrepo"
    codex_out = render_connect_snippet("codex", "/usr/local/bin/uv", proj)
    assert "[mcp_servers.copyrepo]" in codex_out
    assert "codex mcp add copyrepo" in codex_out

    claude_out = render_connect_snippet("claude-code", "/usr/local/bin/uv", proj)
    assert "claude mcp add copyrepo" in claude_out
    assert '"copyrepo-mcp"' in claude_out

    # Test JSON safe merge with .bak backup preserving unrelated servers.
    json_cfg = tmp_path / "mcp_config.json"
    json_cfg.write_text(
        json.dumps({"mcpServers": {"other": {"command": "node", "args": ["a.js"]}}}),
        encoding="utf-8",
    )
    bak = _install_json_mcp_config(
        json_cfg, {"command": "/usr/local/bin/uv", "args": ["run", "copyrepo-mcp"]}
    )
    assert bak is not None and bak.exists()
    merged = json.loads(json_cfg.read_text(encoding="utf-8"))
    assert "other" in merged["mcpServers"]
    assert "copyrepo" in merged["mcpServers"]

    # Test Codex TOML safe upsert with .bak backup preserving unrelated sections.
    toml_cfg = tmp_path / "config.toml"
    toml_cfg.write_text("[mcp_servers.other]\ncommand = \"node\"\n", encoding="utf-8")
    toml_bak = _install_codex_toml_config(
        toml_cfg, '[mcp_servers.copyrepo]\ncommand = "/usr/local/bin/uv"\nargs = ["run"]\n'
    )
    assert toml_bak is not None and toml_bak.exists()
    updated_toml = toml_cfg.read_text(encoding="utf-8")
    assert "[mcp_servers.other]" in updated_toml
    assert "[mcp_servers.copyrepo]" in updated_toml


@respx.mock
async def test_pipeline_dual_discovery_hydration_and_recency_prerank(
    tmp_path: Path,
) -> None:
    settings = Settings(cache_path=tmp_path / "cache.db", max_concurrency=4)

    # GitHub search returns only a noisy telegram repo (off-domain)
    respx.get("https://api.github.com/search/repositories").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        **_gh_item("noisy/telegram-voice-bot", 5000, "MIT"),
                        "description": "Telegram voice call bot",
                        "topics": ["telegram", "voice"],
                    }
                ]
            },
        )
    )
    # Registry discovers Pycord-Development/pycord directly from query token "py-cord"
    respx.get(
        "https://packages.ecosyste.ms/api/v1/registries/pypi.org/packages/py-cord"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "ecosystem": "pypi",
                "name": "py-cord",
                "downloads": 2_500_000,
                "dependent_repos_count": 3200,
                "repository_url": "https://github.com/Pycord-Development/pycord",
                "latest_release_published_at": "2026-11-30T00:00:00Z",
            },
        )
    )
    respx.get(url__startswith="https://packages.ecosyste.ms/api/v1/registries/").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://api.github.com/repos/Pycord-Development/pycord").mock(
        return_value=httpx.Response(
            200,
            json={
                **_gh_item("Pycord-Development/pycord", 4500, "MIT"),
                "description": "Python Discord API wrapper with voice support",
                "forks_count": 800,
                "topics": ["discord", "voice", "python"],
            },
        )
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/contents$").mock(
        return_value=httpx.Response(
            200, json=[{"name": "pyproject.toml"}, {"name": ".github"}]
        )
    )
    respx.get("https://packages.ecosyste.ms/api/v1/packages/lookup").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://api.deps.dev/v3/").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/contributors(\?.*)?$").mock(
        return_value=httpx.Response(200, json=[{"login": "a"}, {"login": "b"}, {"login": "c"}])
    )
    respx.get("https://api.github.com/repos/noisy/telegram-voice-bot").mock(
        return_value=httpx.Response(200, json=_gh_item("noisy/telegram-voice-bot", 5000, "MIT"))
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/releases/latest$").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://api.scorecard.dev/projects/").mock(
        return_value=httpx.Response(404)
    )

    request = AuditRequest(
        targets=[
            CapabilityTarget(name="discord_voice", queries=["py-cord voice"]),
        ],
        stack="python",
        top_k=2,
    )
    result = await run_audit(request, settings=settings, now=NOW)
    top_repos = result.results[0].top_repos
    assert len(top_repos) == 2
    assert top_repos[0].repo.full_name == "Pycord-Development/pycord"
    assert top_repos[0].package.dependent_repos_count == 3200
    assert "OFF-DOMAIN" in top_repos[1].flags


@respx.mock
async def test_pipeline_single_stale_fallback_when_fresh_empty(tmp_path: Path) -> None:
    settings = Settings(cache_path=tmp_path / "cache.db", max_concurrency=4)
    seen_q: list[str] = []

    def _search_handler(req: httpx.Request) -> httpx.Response:
        q = req.url.params.get("q", "")
        seen_q.append(q)
        if "pushed:>" in q:
            return httpx.Response(200, json={"items": []})
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        **_gh_item("legacy/old-tool", 600, "MIT"),
                        "pushed_at": "2023-01-01T00:00:00Z",
                    }
                ]
            },
        )

    respx.get("https://api.github.com/search/repositories").mock(
        side_effect=_search_handler
    )
    respx.get(url__startswith="https://packages.ecosyste.ms/api/v1/registries/").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/contents$").mock(
        return_value=httpx.Response(200, json=[{"name": "pyproject.toml"}])
    )
    respx.get("https://packages.ecosyste.ms/api/v1/packages/lookup").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://api.deps.dev/v3/").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/contributors(\?.*)?$").mock(
        return_value=httpx.Response(200, json=[{"login": "a"}])
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/[^/]+/[^/]+$").mock(
        return_value=httpx.Response(200, json=_gh_item("legacy/old-tool", 600, "MIT"))
    )
    respx.get(url__regex=r"^https://api\.github\.com/repos/.+/releases/latest$").mock(
        return_value=httpx.Response(404)
    )
    respx.get(url__startswith="https://api.scorecard.dev/projects/").mock(
        return_value=httpx.Response(404)
    )

    request = AuditRequest(
        targets=[CapabilityTarget(name="niche", queries=["niche-legacy"])],
        stack="python",
        max_age_days=540,
    )
    result = await run_audit(request, settings=settings, now=NOW)
    assert any("pushed:>" in q for q in seen_q)
    assert any("pushed:>" not in q for q in seen_q)
    assert len(result.results[0].top_repos) == 1
    assert "STALE" in result.results[0].top_repos[0].flags
