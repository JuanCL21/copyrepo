"""Async ecosyste.ms provider for repository-to-package mapping and download metrics."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any

import httpx

from copyrepo.cache import SQLiteCache, make_cache_key
from copyrepo.config import Settings
from copyrepo.models import PackageMetrics

logger = logging.getLogger("copyrepo.providers.ecosystems")

STACK_REGISTRY: dict[str, str] = {
    "python": "pypi.org",
    "node": "npmjs.org",
    "javascript": "npmjs.org",
    "typescript": "npmjs.org",
    "rust": "crates.io",
}

_STACK_TO_ECOSYSTEMS: dict[str, set[str]] = {
    "python": {"pypi", "python"},
    "py": {"pypi", "python"},
    "node": {"npm", "npmjs"},
    "nodejs": {"npm", "npmjs"},
    "javascript": {"npm", "npmjs"},
    "js": {"npm", "npmjs"},
    "typescript": {"npm", "npmjs"},
    "ts": {"npm", "npmjs"},
    "rust": {"cargo", "crates"},
    "go": {"go", "golang"},
    "golang": {"go", "golang"},
    "ruby": {"rubygems"},
    "php": {"packagist"},
    "java": {"maven"},
    "kotlin": {"maven"},
    "csharp": {"nuget"},
    "c#": {"nuget"},
    "dotnet": {"nuget"},
}

_STOPWORDS: frozenset[str] = frozenset(
    {
        "python",
        "bot",
        "api",
        "voice",
        "client",
        "library",
        "sdk",
        "local",
        "offline",
        "async",
        "audio",
        "video",
        "windows",
        "linux",
        "automation",
        "chrome",
        "receive",
        "resample",
        "virtual",
        "camera",
        "google",
        "meta",
        "facebook",
    }
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,}$")
_GH_REPO_URL_RE = re.compile(r"github\.com/([^/]+)/([^/#?]+)", re.IGNORECASE)


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _select_best_package(
    records: list[dict[str, Any]],
    stack: str | None = None,
) -> dict[str, Any] | None:
    if not records:
        return None

    pool = records
    if stack:
        expected = _STACK_TO_ECOSYSTEMS.get(stack.strip().lower(), {stack.strip().lower()})
        matched = [
            rec
            for rec in records
            if str(rec.get("ecosystem") or "").strip().lower() in expected
        ]
        if matched:
            pool = matched

    def _rank_key(rec: dict[str, Any]) -> tuple[int, int]:
        downloads = rec.get("downloads")
        dl_score = int(downloads) if isinstance(downloads, (int, float)) else -1
        has_release = 1 if rec.get("latest_release_published_at") else 0
        return (dl_score, has_release)

    return max(pool, key=_rank_key)


def _extract_package_metrics(record: dict[str, Any]) -> PackageMetrics:
    raw_downloads = record.get("downloads")
    downloads = (
        max(0, int(raw_downloads))
        if isinstance(raw_downloads, (int, float))
        else None
    )
    raw_dependents = record.get("dependent_repos_count")
    dependents = (
        max(0, int(raw_dependents))
        if isinstance(raw_dependents, (int, float))
        else None
    )
    raw_eco = record.get("ecosystem")
    ecosystem = str(raw_eco).strip().lower() if raw_eco else None
    raw_name = record.get("name")
    pkg_name = str(raw_name).strip() if raw_name else None
    registry_url = record.get("package_manager_url") or record.get("registry_url")

    return PackageMetrics(
        ecosystem=ecosystem,
        package_name=pkg_name,
        downloads_monthly=downloads,
        dependent_repos_count=dependents,
        latest_release_at=_parse_dt(record.get("latest_release_published_at")),
        registry_url=str(registry_url) if registry_url else None,
    )


def _extract_candidate_slugs(queries: list[str], max_slugs: int = 6) -> list[str]:
    """Extract deduplicated registry package slugs (tokens + 2-word hyphenated bigrams)."""
    slugs: list[str] = []
    seen: set[str] = set()

    def _add(slug: str) -> None:
        if len(slugs) >= max_slugs:
            return
        if slug not in seen and _SLUG_RE.match(slug):
            seen.add(slug)
            slugs.append(slug)

    for raw_query in queries:
        words = [w.strip().lower() for w in raw_query.split() if w.strip()]
        if len(words) == 2:
            bigram = f"{words[0]}-{words[1]}"
            _add(bigram)
        for word in words:
            if word in _STOPWORDS:
                continue
            _add(word)
        if len(slugs) >= max_slugs:
            break

    return slugs[:max_slugs]


def _parse_github_slug(repo_url: Any) -> str | None:
    if not isinstance(repo_url, str) or not repo_url.strip():
        return None
    match = _GH_REPO_URL_RE.search(repo_url.strip())
    if not match:
        return None
    owner, repo = match.group(1), match.group(2)
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not owner or not repo:
        return None
    return f"{owner}/{repo}"


class EcosystemsProvider:
    """Async client for packages.ecosyste.ms repository-to-package lookup."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        settings: Settings,
        cache: SQLiteCache | None = None,
    ) -> None:
        self._client = client
        self._settings = settings
        self._cache = cache

    def _headers(self) -> dict[str, str]:
        ua = self._settings.user_agent
        if self._settings.ecosystems_mailto:
            ua = f"{ua} (mailto:{self._settings.ecosystems_mailto})"
        return {
            "Accept": "application/json",
            "User-Agent": ua,
        }

    async def lookup_package(
        self,
        full_name: str,
        html_url: str | None = None,
        stack: str | None = None,
    ) -> tuple[PackageMetrics, str | None]:
        """Resolve a GitHub repository URL to its primary published package metadata."""
        cache_key = (
            make_cache_key("ecosystems_v2", full_name, stack.strip().lower())
            if stack
            else make_cache_key("ecosystems_v2", full_name)
        )
        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if isinstance(cached, dict):
                return PackageMetrics.model_validate(cached), None

        repo_url = (html_url or f"https://github.com/{full_name}").rstrip("/")
        url = f"{self._settings.ecosystems_api_base.rstrip('/')}/packages/lookup"
        params: dict[str, str] = {"repository_url": repo_url}
        if self._settings.ecosystems_mailto:
            params["mailto"] = self._settings.ecosystems_mailto

        try:
            response = await self._client.get(
                url,
                params=params,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
        except httpx.TimeoutException:
            logger.warning("ecosyste.ms timed out for %s", full_name)
            return PackageMetrics(), "ecosystems:timeout"
        except httpx.HTTPError as exc:
            logger.warning("ecosyste.ms error for %s: %s", full_name, exc)
            return PackageMetrics(), "ecosystems:network_error"

        if response.status_code == 404:
            empty = PackageMetrics()
            if self._cache is not None:
                self._cache.set(cache_key, empty.model_dump(mode="json"))
            return empty, None
        if response.status_code == 429:
            return PackageMetrics(), "ecosystems:rate_limited(429)"
        if response.status_code >= 400:
            return PackageMetrics(), f"ecosystems:http_{response.status_code}"

        try:
            payload = response.json()
        except ValueError:
            return PackageMetrics(), "ecosystems:invalid_json"

        records: list[dict[str, Any]]
        if isinstance(payload, list):
            records = [r for r in payload if isinstance(r, dict)]
        elif isinstance(payload, dict) and payload.get("name"):
            records = [payload]
        else:
            records = []

        best = _select_best_package(records, stack=stack)
        if best is None:
            empty = PackageMetrics()
            if self._cache is not None:
                self._cache.set(cache_key, empty.model_dump(mode="json"))
            return empty, None

        metrics = _extract_package_metrics(best)

        if self._cache is not None:
            self._cache.set(cache_key, metrics.model_dump(mode="json"))
        return metrics, None

    async def discover_packages(
        self,
        queries: list[str],
        stack: str | None,
    ) -> list[dict[str, Any]]:
        """Discover GitHub repositories directly via ecosyste.ms package registry lookups."""
        if not stack:
            return []
        registry = STACK_REGISTRY.get(stack.strip().lower())
        if not registry:
            return []

        slugs = _extract_candidate_slugs(queries, max_slugs=6)
        if not slugs:
            return []

        discovered: list[dict[str, Any]] = []
        seen_repos: set[str] = set()
        params: dict[str, str] = {}
        if self._settings.ecosystems_mailto:
            params["mailto"] = self._settings.ecosystems_mailto

        for slug in slugs:
            cache_key = make_cache_key("ecosystems_reg", registry, slug)
            record: dict[str, Any] | None = None

            if self._cache is not None:
                cached = self._cache.get(cache_key)
                if isinstance(cached, dict):
                    if cached.get("_miss"):
                        continue
                    record = cached

            if record is None:
                url = (
                    f"{self._settings.ecosystems_api_base.rstrip('/')}"
                    f"/registries/{registry}/packages/{slug}"
                )
                try:
                    response = await self._client.get(
                        url,
                        params=params or None,
                        headers=self._headers(),
                        timeout=self._settings.http_timeout_seconds,
                    )
                except httpx.HTTPError:
                    continue

                if response.status_code == 404:
                    if self._cache is not None:
                        self._cache.set(cache_key, {"_miss": True})
                    continue
                if response.status_code >= 400:
                    continue

                try:
                    payload = response.json()
                except ValueError:
                    continue
                if not isinstance(payload, dict):
                    continue
                record = payload
                if self._cache is not None:
                    self._cache.set(cache_key, record)

            full_name = _parse_github_slug(record.get("repository_url"))
            if not full_name:
                continue
            repo_key = full_name.lower()
            if repo_key in seen_repos:
                continue
            seen_repos.add(repo_key)

            discovered.append(
                {
                    "full_name": full_name,
                    "repository_url": record.get("repository_url"),
                    "package": _extract_package_metrics(record),
                }
            )

        return discovered
