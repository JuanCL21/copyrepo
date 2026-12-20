"""Mocked HTTP tests (respx) for GitHub, deps.dev, and ecosyste.ms providers."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from copyrepo.cache import SQLiteCache
from copyrepo.config import Settings
from copyrepo.providers import (
    DepsDevProvider,
    EcosystemsProvider,
    GitHubProvider,
)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        github_token="test-token",
        ecosystems_mailto="dev@example.com",
        cache_path=tmp_path / "cache.db",
        http_timeout_seconds=2.0,
    )


@respx.mock
async def test_github_search_relevance_query_and_cache(settings: Settings) -> None:
    seen_queries: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_queries.append(request.url.params.get("q", ""))
        assert "sort" not in request.url.params
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "full_name": "openai/whisper",
                        "html_url": "https://github.com/openai/whisper",
                        "description": "Robust Speech Recognition",
                        "language": "Python",
                        "stargazers_count": 110000,
                        "forks_count": 12000,
                        "open_issues_count": 40,
                        "archived": False,
                        "disabled": False,
                        "default_branch": "main",
                        "license": {"spdx_id": "MIT"},
                        "pushed_at": "2026-12-01T10:00:00Z",
                        "created_at": "2022-09-01T00:00:00Z",
                        "topics": ["whisper", "speech-recognition"],
                    }
                ]
            },
        )

    route = respx.get("https://api.github.com/search/repositories").mock(
        side_effect=_handler
    )

    with SQLiteCache(settings.cache_path) as cache:
        async with httpx.AsyncClient() as client:
            gh = GitHubProvider(client, settings, cache)
            repos, warn = await gh.search_repositories("whisper python", stack="python")
            assert warn is None
            assert len(repos) == 1
            assert repos[0].full_name == "openai/whisper"
            # Redundant "python" token stripped and metadata qualifier applied.
            assert seen_queries[0] == "whisper in:name,description,topics language:Python archived:false"
            assert route.call_count == 1

            # Second call serves from cache without hitting HTTP.
            repos_cached, warn_cached = await gh.search_repositories(
                "whisper python", stack="python"
            )
            assert warn_cached is None
            assert len(repos_cached) == 1
            assert route.call_count == 1


@respx.mock
async def test_github_search_broad_fallback_on_empty_strict(settings: Settings) -> None:
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("q", "")
        calls.append(q)
        if "in:name,description,topics" in q:
            return httpx.Response(200, json={"items": []})
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "full_name": "org/fallback-lib",
                        "html_url": "https://github.com/org/fallback-lib",
                        "language": "Python",
                        "stargazers_count": 500,
                    }
                ]
            },
        )

    respx.get("https://api.github.com/search/repositories").mock(side_effect=_handler)
    async with httpx.AsyncClient() as client:
        gh = GitHubProvider(client, settings)
        repos, warn = await gh.search_repositories("rare niche phrase", stack="python")
        assert warn is None
        assert len(repos) == 1
        assert repos[0].full_name == "org/fallback-lib"
        assert len(calls) == 2
        assert "in:name,description,topics" in calls[0]
        assert "in:name,description,topics" not in calls[1]


@respx.mock
async def test_github_search_rate_limit_and_timeout(settings: Settings) -> None:
    respx.get("https://api.github.com/search/repositories").mock(
        return_value=httpx.Response(429, json={"message": "API rate limit exceeded"})
    )
    async with httpx.AsyncClient() as client:
        gh = GitHubProvider(client, settings)
        repos, warn = await gh.search_repositories("pdf")
        assert repos == []
        assert warn == "github:rate_limited(429)"

    respx.get("https://api.github.com/search/repositories").mock(
        side_effect=httpx.ReadTimeout("timed out")
    )
    async with httpx.AsyncClient() as client:
        gh = GitHubProvider(client, settings)
        repos, warn = await gh.search_repositories("pdf")
        assert repos == []
        assert warn == "github:timeout"


@respx.mock
async def test_github_root_hygiene_probe(settings: Settings) -> None:
    respx.get("https://api.github.com/repos/org/tool/contents").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"name": "Dockerfile"},
                {"name": "docker-compose.yml"},
                {"name": ".github"},
                {"name": "LICENSE"},
                {"name": "pyproject.toml"},
                {"name": "cmd"},
            ],
        )
    )
    respx.get("https://api.github.com/repos/org/missing/contents").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://api.github.com/repos/org/limited/contents").mock(
        return_value=httpx.Response(403)
    )

    async with httpx.AsyncClient() as client:
        gh = GitHubProvider(client, settings)
        hygiene, warn = await gh.probe_root_hygiene("org/tool")
        assert warn is None
        assert hygiene.has_dockerfile is True
        assert hygiene.has_compose is True
        assert hygiene.has_ci is True
        assert hygiene.has_license_file is True
        assert hygiene.has_package_manifest is True
        assert hygiene.has_cli_markers is True

        empty, warn_404 = await gh.probe_root_hygiene("org/missing")
        assert warn_404 is None
        assert empty.has_dockerfile is False

        _, warn_403 = await gh.probe_root_hygiene("org/limited")
        assert warn_403 == "github_root:rate_limited(403)"


@respx.mock
async def test_depsdev_success_404_429_timeout(settings: Settings) -> None:
    respx.get("https://api.deps.dev/v3/projects/github.com%2Fpallets%2Fflask").mock(
        return_value=httpx.Response(
            200,
            json={"scorecard": {"overallScore": 7.1}, "license": "BSD-3-Clause"},
        )
    )
    respx.get("https://api.deps.dev/v3/systems/PYPI/packages/flask").mock(
        return_value=httpx.Response(
            200,
            json={
                "versions": [
                    {"versionKey": {"version": "3.1.0"}, "isDefault": True}
                ]
            },
        )
    )
    respx.get(
        "https://api.deps.dev/v3/systems/PYPI/packages/flask/versions/3.1.0"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"licenses": ["BSD-3-Clause"], "advisoryKeys": [{"id": "GHSA-1"}]},
        )
    )
    respx.get("https://api.deps.dev/v3/projects/github.com%2Forg%2F404").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://api.scorecard.dev/projects/github.com/org/404").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://api.scorecard.dev/projects/github.com/org/429").mock(
        return_value=httpx.Response(404)
    )
    respx.get("https://api.deps.dev/v3/projects/github.com%2Forg%2F429").mock(
        return_value=httpx.Response(429)
    )
    respx.get("https://api.deps.dev/v3/projects/github.com%2Forg%2Fslow").mock(
        side_effect=httpx.ReadTimeout("timeout")
    )

    async with httpx.AsyncClient() as client:
        dd = DepsDevProvider(client, settings)

        sec, warn = await dd.fetch_security_metrics(
            "pallets/flask", ecosystem="pypi", package_name="flask"
        )
        assert warn is None
        assert sec.scorecard_score == 7.1
        assert sec.osv_total_count == 1
        assert sec.depsdev_license == "BSD-3-Clause"

        sec_404, warn_404 = await dd.fetch_security_metrics("org/404")
        assert warn_404 is None
        assert sec_404.scorecard_score is None

        _, warn_429 = await dd.fetch_security_metrics("org/429")
        assert warn_429 == "depsdev:rate_limited(429)"

        _, warn_to = await dd.fetch_security_metrics("org/slow")
        assert warn_to == "depsdev:timeout"


@respx.mock
async def test_ecosystems_lookup_with_mailto_and_errors(settings: Settings) -> None:
    respx.get(
        "https://packages.ecosyste.ms/api/v1/packages/lookup",
        params={
            "repository_url": "https://github.com/py-pdf/pypdf",
            "mailto": "dev@example.com",
        },
    ).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "ecosystem": "pypi",
                    "name": "pypdf-legacy",
                    "downloads": 500,
                    "latest_release_published_at": "2024-01-01T00:00:00Z",
                },
                {
                    "ecosystem": "pypi",
                    "name": "pypdf",
                    "downloads": 12000000,
                    "latest_release_published_at": "2026-11-15T00:00:00Z",
                    "package_manager_url": "https://pypi.org/project/pypdf/",
                },
            ],
        )
    )
    respx.get(
        "https://packages.ecosyste.ms/api/v1/packages/lookup",
        params={
            "repository_url": "https://github.com/org/none",
            "mailto": "dev@example.com",
        },
    ).mock(return_value=httpx.Response(404))
    respx.get(
        "https://packages.ecosyste.ms/api/v1/packages/lookup",
        params={
            "repository_url": "https://github.com/org/limited",
            "mailto": "dev@example.com",
        },
    ).mock(return_value=httpx.Response(429))
    respx.get(
        "https://packages.ecosyste.ms/api/v1/packages/lookup",
        params={
            "repository_url": "https://github.com/org/slow",
            "mailto": "dev@example.com",
        },
    ).mock(side_effect=httpx.ConnectTimeout("timeout"))

    async with httpx.AsyncClient() as client:
        eco = EcosystemsProvider(client, settings)

        pkg, warn = await eco.lookup_package("py-pdf/pypdf")
        assert warn is None
        assert pkg.ecosystem == "pypi"
        assert pkg.package_name == "pypdf"
        assert pkg.downloads_monthly == 12000000

        empty, warn_404 = await eco.lookup_package("org/none")
        assert warn_404 is None
        assert empty.package_name is None

        _, warn_429 = await eco.lookup_package("org/limited")
        assert warn_429 == "ecosystems:rate_limited(429)"

        _, warn_to = await eco.lookup_package("org/slow")
        assert warn_to == "ecosystems:timeout"


@respx.mock
async def test_github_freshness_injection_and_get_repo_cache(settings: Settings) -> None:
    from datetime import datetime, timezone

    seen_queries: list[str] = []

    def _search_handler(request: httpx.Request) -> httpx.Response:
        seen_queries.append(request.url.params.get("q", ""))
        return httpx.Response(200, json={"items": []})

    respx.get("https://api.github.com/search/repositories").mock(
        side_effect=_search_handler
    )
    repo_route = respx.get("https://api.github.com/repos/Pycord-Development/pycord").mock(
        return_value=httpx.Response(
            200,
            json={
                "full_name": "Pycord-Development/pycord",
                "html_url": "https://github.com/Pycord-Development/pycord",
                "description": "Pycord is a modern Python wrapper for Discord",
                "language": "Python",
                "stargazers_count": 4200,
                "forks_count": 750,
                "open_issues_count": 90,
                "pushed_at": "2026-12-01T00:00:00Z",
                "license": {"spdx_id": "MIT"},
                "topics": ["discord", "python"],
            },
        )
    )

    fixed_now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    with SQLiteCache(settings.cache_path) as cache:
        async with httpx.AsyncClient() as client:
            gh = GitHubProvider(client, settings, cache)
            await gh.search_repositories(
                "discord voice", stack="python", max_age_days=540, now=fixed_now
            )
            assert "pushed:>2025-06-23" in seen_queries[0]

            # Does not duplicate pushed: if already present
            await gh.search_repositories(
                "discord pushed:>2026-01-01", stack="python", max_age_days=540, now=fixed_now
            )
            assert seen_queries[-1].count("pushed:") == 1

            repo, warn = await gh.get_repo("Pycord-Development/pycord")
            assert warn is None
            assert repo is not None
            assert repo.full_name == "Pycord-Development/pycord"
            assert repo.forks_count == 750
            assert repo.open_issues_count == 90
            assert repo_route.call_count == 1

            # Cached hit
            repo2, warn2 = await gh.get_repo("Pycord-Development/pycord")
            assert warn2 is None and repo2 is not None
            assert repo_route.call_count == 1


@respx.mock
async def test_ecosystems_dependents_stack_selection_and_discover(
    settings: Settings,
) -> None:
    respx.get("https://packages.ecosyste.ms/api/v1/packages/lookup").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "ecosystem": "npm",
                    "name": "playwright",
                    "downloads": 50000000,
                    "dependent_repos_count": 80000,
                },
                {
                    "ecosystem": "pypi",
                    "name": "playwright",
                    "downloads": 9000000,
                    "dependent_repos_count": 12000,
                },
            ],
        )
    )
    respx.get("https://packages.ecosyste.ms/api/v1/registries/pypi.org/packages/python-soxr").mock(
        return_value=httpx.Response(
            200,
            json={
                "ecosystem": "pypi",
                "name": "soxr",
                "downloads": 1800000,
                "dependent_repos_count": 420,
                "repository_url": "https://github.com/dofuuz/python-soxr.git",
            },
        )
    )
    respx.get("https://packages.ecosyste.ms/api/v1/registries/pypi.org/packages/soxr").mock(
        return_value=httpx.Response(404)
    )

    with SQLiteCache(settings.cache_path) as cache:
        async with httpx.AsyncClient() as client:
            eco = EcosystemsProvider(client, settings, cache)

            pkg, warn = await eco.lookup_package("microsoft/playwright-python", stack="python")
            assert warn is None
            assert pkg.ecosystem == "pypi"
            assert pkg.downloads_monthly == 9000000
            assert pkg.dependent_repos_count == 12000

            found = await eco.discover_packages(["python soxr"], stack="python")
            assert len(found) == 1
            assert found[0]["full_name"] == "dofuuz/python-soxr"
            assert found[0]["package"].dependent_repos_count == 420

            # Unsupported stack returns empty list
            assert await eco.discover_packages(["python soxr"], stack="cobol") == []
