"""Async ecosyste.ms provider for repository-to-package mapping and download metrics."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx

from copyrepo.cache import SQLiteCache, make_cache_key
from copyrepo.config import Settings
from copyrepo.models import PackageMetrics

logger = logging.getLogger("copyrepo.providers.ecosystems")


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _select_best_package(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not records:
        return None

    def _rank_key(rec: dict[str, Any]) -> tuple[int, int]:
        downloads = rec.get("downloads")
        dl_score = int(downloads) if isinstance(downloads, (int, float)) else -1
        has_release = 1 if rec.get("latest_release_published_at") else 0
        return (dl_score, has_release)

    return max(records, key=_rank_key)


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
    ) -> tuple[PackageMetrics, str | None]:
        """Resolve a GitHub repository URL to its primary published package metadata."""
        cache_key = make_cache_key("ecosystems", full_name)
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

        best = _select_best_package(records)
        if best is None:
            empty = PackageMetrics()
            if self._cache is not None:
                self._cache.set(cache_key, empty.model_dump(mode="json"))
            return empty, None

        raw_downloads = best.get("downloads")
        downloads = (
            max(0, int(raw_downloads))
            if isinstance(raw_downloads, (int, float))
            else None
        )
        raw_eco = best.get("ecosystem")
        ecosystem = str(raw_eco).strip().lower() if raw_eco else None
        raw_name = best.get("name")
        pkg_name = str(raw_name).strip() if raw_name else None
        registry_url = best.get("package_manager_url") or best.get("registry_url")

        metrics = PackageMetrics(
            ecosystem=ecosystem,
            package_name=pkg_name,
            downloads_monthly=downloads,
            latest_release_at=_parse_dt(best.get("latest_release_published_at")),
            registry_url=str(registry_url) if registry_url else None,
        )

        if self._cache is not None:
            self._cache.set(cache_key, metrics.model_dump(mode="json"))
        return metrics, None
