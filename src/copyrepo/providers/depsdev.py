"""Async deps.dev v3 provider for OpenSSF Scorecard, OSV advisories, and licenses."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import httpx

from copyrepo.cache import SQLiteCache, make_cache_key
from copyrepo.config import Settings
from copyrepo.models import SecurityMetrics

logger = logging.getLogger("copyrepo.providers.depsdev")

_ECOSYSTEM_TO_DEPSDEV_SYSTEM: dict[str, str] = {
    "pypi": "PYPI",
    "npm": "NPM",
    "cargo": "CARGO",
    "go": "GO",
    "golang": "GO",
    "maven": "MAVEN",
    "nuget": "NUGET",
}


def _extract_scorecard_score(payload: Any) -> float | None:
    """Extract OpenSSF Scorecard overallScore from a deps.dev v3 project payload."""
    if not isinstance(payload, dict):
        return None
    scorecard = payload.get("scorecard")
    if not isinstance(scorecard, dict):
        return None

    for key in ("overallScore", "overall_score", "score"):
        raw = scorecard.get(key)
        if isinstance(raw, (int, float)):
            return max(0.0, min(10.0, float(raw)))
    return None


class DepsDevProvider:
    """Async client for api.deps.dev/v3 security and license signals."""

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
        return {
            "Accept": "application/json",
            "User-Agent": self._settings.user_agent,
        }

    async def fetch_security_metrics(
        self,
        full_name: str,
        ecosystem: str | None = None,
        package_name: str | None = None,
    ) -> tuple[SecurityMetrics, str | None]:
        """Fetch Scorecard score plus optional package OSV counts and license from deps.dev."""
        eco_key = (ecosystem or "").strip().lower()
        pkg_key = (package_name or "").strip()
        cache_key = make_cache_key("depsdev", full_name, eco_key, pkg_key)

        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if isinstance(cached, dict):
                return SecurityMetrics.model_validate(cached), None

        base = self._settings.depsdev_api_base.rstrip("/")
        project_id = quote(f"github.com/{full_name}", safe="")
        project_url = f"{base}/projects/{project_id}"

        scorecard_score: float | None = None
        depsdev_license: str | None = None
        warning: str | None = None
        cacheable = True

        try:
            resp = await self._client.get(
                project_url,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
            if resp.status_code == 200:
                data = resp.json()
                scorecard_score = _extract_scorecard_score(data)
                raw_lic = data.get("license") if isinstance(data, dict) else None
                if isinstance(raw_lic, str) and raw_lic.strip():
                    depsdev_license = raw_lic.strip()
            elif resp.status_code == 404:
                pass
            elif resp.status_code == 429:
                warning = "depsdev:rate_limited(429)"
                cacheable = False
            elif resp.status_code >= 400:
                warning = f"depsdev:http_{resp.status_code}"
                cacheable = False
        except httpx.TimeoutException:
            logger.warning("deps.dev timed out for %s", full_name)
            return SecurityMetrics(), "depsdev:timeout"
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("deps.dev error for %s: %s", full_name, exc)
            return SecurityMetrics(), "depsdev:error"

        osv_total: int | None = None
        osv_critical: int | None = None
        osv_high: int | None = None

        system = _ECOSYSTEM_TO_DEPSDEV_SYSTEM.get(eco_key)
        if system and pkg_key:
            pkg_lic, pkg_osv, pkg_warn = await self._fetch_package_version_signals(
                base, system, pkg_key
            )
            if pkg_lic and not depsdev_license:
                depsdev_license = pkg_lic
            if pkg_osv is not None:
                osv_total = pkg_osv
                osv_critical = 0
                osv_high = 0
            if pkg_warn and not warning:
                warning = pkg_warn
                cacheable = False

        if scorecard_score is None:
            direct_score = await self._fetch_scorecard_direct(full_name)
            if direct_score is not None:
                scorecard_score = direct_score

        metrics = SecurityMetrics(
            scorecard_score=scorecard_score,
            osv_critical_count=osv_critical,
            osv_high_count=osv_high,
            osv_total_count=osv_total,
            depsdev_license=depsdev_license,
        )

        if cacheable and self._cache is not None:
            self._cache.set(cache_key, metrics.model_dump(mode="json"))

        return metrics, warning

    async def _fetch_scorecard_direct(self, full_name: str) -> float | None:
        """Fallback to api.scorecard.dev when deps.dev has no Scorecard score."""
        cache_key = make_cache_key("scorecard_direct", full_name.lower())
        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if isinstance(cached, dict) and "score" in cached:
                val = cached["score"]
                return float(val) if isinstance(val, (int, float)) else None

        url = f"https://api.scorecard.dev/projects/github.com/{full_name.strip().strip('/')}"
        try:
            resp = await self._client.get(
                url,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
        except httpx.HTTPError:
            return None

        if resp.status_code == 404:
            if self._cache is not None:
                self._cache.set(cache_key, {"score": None})
            return None
        if resp.status_code >= 400:
            return None

        try:
            data = resp.json()
        except ValueError:
            return None

        raw = data.get("score") if isinstance(data, dict) else None
        score = max(0.0, min(10.0, float(raw))) if isinstance(raw, (int, float)) else None
        if self._cache is not None:
            self._cache.set(cache_key, {"score": score})
        return score

    async def _fetch_package_version_signals(
        self,
        base: str,
        system: str,
        package_name: str,
    ) -> tuple[str | None, int | None, str | None]:
        """Fetch default package version license and advisory count from deps.dev."""
        encoded_pkg = quote(package_name, safe="")
        pkg_url = f"{base}/systems/{system}/packages/{encoded_pkg}"
        try:
            resp = await self._client.get(
                pkg_url,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
            if resp.status_code == 404:
                return None, None, None
            if resp.status_code == 429:
                return None, None, "depsdev:rate_limited(429)"
            if resp.status_code >= 400:
                return None, None, None

            pkg_data = resp.json()
            default_version = self._pick_default_version(pkg_data)
            if not default_version:
                return None, None, None

            ver_url = (
                f"{base}/systems/{system}/packages/{encoded_pkg}"
                f"/versions/{quote(default_version, safe='')}"
            )
            ver_resp = await self._client.get(
                ver_url,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
            if ver_resp.status_code != 200:
                return None, None, None

            ver_data = ver_resp.json()
            licenses = ver_data.get("licenses") if isinstance(ver_data, dict) else None
            license_str = (
                str(licenses[0]).strip()
                if isinstance(licenses, list) and licenses
                else None
            )
            advisories = (
                ver_data.get("advisoryKeys") if isinstance(ver_data, dict) else None
            )
            osv_count = len(advisories) if isinstance(advisories, list) else 0
            return license_str, osv_count, None
        except (httpx.HTTPError, ValueError):
            return None, None, None

    @staticmethod
    def _pick_default_version(pkg_data: Any) -> str | None:
        if not isinstance(pkg_data, dict):
            return None
        versions = pkg_data.get("versions")
        if not isinstance(versions, list) or not versions:
            return None
        for entry in versions:
            if isinstance(entry, dict) and entry.get("isDefault"):
                key = entry.get("versionKey")
                if isinstance(key, dict) and key.get("version"):
                    return str(key["version"])
        last = versions[-1]
        if isinstance(last, dict):
            key = last.get("versionKey")
            if isinstance(key, dict) and key.get("version"):
                return str(key["version"])
        return None
