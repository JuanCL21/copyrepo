"""Async GitHub Search and lightweight root-file hygiene probe provider."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from copyrepo.cache import SQLiteCache, make_cache_key
from copyrepo.config import Settings
from copyrepo.models import RepoCandidate, RepoHygiene

logger = logging.getLogger("copyrepo.providers.github")

_STACK_TO_GH_LANGUAGE: dict[str, str] = {
    "python": "Python",
    "py": "Python",
    "typescript": "TypeScript",
    "ts": "TypeScript",
    "javascript": "JavaScript",
    "js": "JavaScript",
    "node": "JavaScript",
    "nodejs": "JavaScript",
    "go": "Go",
    "golang": "Go",
    "rust": "Rust",
    "java": "Java",
    "kotlin": "Kotlin",
    "ruby": "Ruby",
    "php": "PHP",
    "csharp": "C#",
    "c#": "C#",
    "dotnet": "C#",
    "cpp": "C++",
    "c++": "C++",
    "c": "C",
    "swift": "Swift",
    "elixir": "Elixir",
    "dart": "Dart",
    "scala": "Scala",
}

_STACK_REDUNDANT_TOKENS: dict[str, set[str]] = {
    "python": {"python", "python3", "py"},
    "py": {"python", "python3", "py"},
    "typescript": {"typescript", "ts"},
    "ts": {"typescript", "ts"},
    "javascript": {"javascript", "js", "node", "nodejs"},
    "js": {"javascript", "js", "node", "nodejs"},
    "node": {"javascript", "js", "node", "nodejs"},
    "nodejs": {"javascript", "js", "node", "nodejs"},
    "go": {"go", "golang"},
    "golang": {"go", "golang"},
    "rust": {"rust", "rustlang"},
    "java": {"java"},
    "kotlin": {"kotlin"},
    "ruby": {"ruby"},
    "php": {"php"},
    "csharp": {"csharp", "c#", "dotnet"},
    "c#": {"csharp", "c#", "dotnet"},
    "dotnet": {"csharp", "c#", "dotnet"},
}

_PACKAGE_MANIFESTS = frozenset(
    {
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "package.json",
        "cargo.toml",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "gemfile",
        "composer.json",
        "mix.exs",
        "pubspec.yaml",
        "package.swift",
    }
)

_COMPOSE_FILES = frozenset(
    {
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yml",
        "compose.yaml",
    }
)

_CI_MARKERS = frozenset(
    {
        ".github",
        ".gitlab-ci.yml",
        ".circleci",
        "jenkinsfile",
        ".travis.yml",
    }
)

_CLI_MARKERS = frozenset({"cmd", "bin", "cli", "cli.py", "main.go"})


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parse_repo_item(item: dict[str, Any]) -> RepoCandidate | None:
    full_name = item.get("full_name")
    html_url = item.get("html_url")
    if not full_name or not html_url:
        return None

    license_obj = item.get("license")
    spdx: str | None = None
    if isinstance(license_obj, dict):
        raw_spdx = license_obj.get("spdx_id")
        if isinstance(raw_spdx, str) and raw_spdx and raw_spdx.upper() != "NOASSERTION":
            spdx = raw_spdx

    topics = item.get("topics")
    clean_topics = [str(t) for t in topics] if isinstance(topics, list) else []

    return RepoCandidate(
        full_name=str(full_name),
        html_url=str(html_url),
        description=item.get("description"),
        language=item.get("language"),
        stars=int(item.get("stargazers_count") or 0),
        forks=int(item.get("forks_count") or 0),
        open_issues=int(item.get("open_issues_count") or 0),
        archived=bool(item.get("archived", False)),
        disabled=bool(item.get("disabled", False)),
        default_branch=str(item.get("default_branch") or "main"),
        license_spdx=spdx,
        pushed_at=_parse_dt(item.get("pushed_at")),
        created_at=_parse_dt(item.get("created_at")),
        topics=clean_topics,
    )


def _classify_root_files(names: list[str]) -> RepoHygiene:
    lowered = [name.strip().lower() for name in names if name and name.strip()]
    return RepoHygiene(
        has_dockerfile=any(
            n == "dockerfile" or n.startswith("dockerfile.") for n in lowered
        ),
        has_compose=any(n in _COMPOSE_FILES for n in lowered),
        has_ci=any(n in _CI_MARKERS for n in lowered),
        has_license_file=any(
            n.startswith("license") or n.startswith("copying") for n in lowered
        ),
        has_package_manifest=any(n in _PACKAGE_MANIFESTS for n in lowered),
        has_cli_markers=any(n in _CLI_MARKERS for n in lowered),
        root_files=lowered[:30],
    )


def _strip_redundant_stack_terms(query: str, stack: str | None) -> str:
    """Remove redundant language words when GitHub language:<X> qualifier is applied."""
    base = re.sub(r"\s+", " ", query.strip())
    if not stack:
        return base
    redundant = _STACK_REDUNDANT_TOKENS.get(stack.strip().lower())
    if not redundant:
        return base
    tokens = base.split(" ")
    kept = [tok for tok in tokens if tok.lower() not in redundant]
    return " ".join(kept) if kept else base


class GitHubProvider:
    """Async client for GitHub repository discovery and root-file probing."""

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
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": self._settings.user_agent,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._settings.github_token:
            headers["Authorization"] = f"Bearer {self._settings.github_token}"
        return headers

    def _build_search_query(
        self,
        query: str,
        stack: str | None,
        *,
        restrict_metadata: bool = True,
        include_archived: bool = False,
        max_age_days: int | None = None,
        now: datetime | None = None,
    ) -> str:
        """Build a high-precision GitHub repository search query."""
        stack_key = stack.strip().lower() if stack else None
        gh_lang = _STACK_TO_GH_LANGUAGE.get(stack_key) if stack_key else None
        cleaned = _strip_redundant_stack_terms(query, stack_key) if gh_lang else query.strip()

        parts = [cleaned]
        if restrict_metadata and "in:" not in cleaned.lower():
            parts.append("in:name,description,topics")
        if gh_lang:
            parts.append(f"language:{gh_lang}")
        elif stack_key:
            parts.append(stack_key)
        if not include_archived:
            parts.append("archived:false")
        if max_age_days is not None and "pushed:" not in cleaned.lower():
            ref_now = now.astimezone(timezone.utc) if (now and now.tzinfo) else (
                now.replace(tzinfo=timezone.utc) if now else datetime.now(timezone.utc)
            )
            cutoff = (ref_now - timedelta(days=max_age_days)).strftime("%Y-%m-%d")
            parts.append(f"pushed:>{cutoff}")
        return " ".join(parts)

    async def _execute_search(
        self,
        full_query: str,
        per_page: int,
    ) -> tuple[list[RepoCandidate], str | None]:
        url = f"{self._settings.github_api_base.rstrip('/')}/search/repositories"
        # Omit sort=stars so GitHub ranks by match relevance + popularity, avoiding
        # unrelated mega-repos that merely mention a keyword in README prose.
        params = {
            "q": full_query,
            "per_page": str(max(1, min(per_page, 30))),
        }

        try:
            response = await self._client.get(
                url,
                params=params,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
        except httpx.TimeoutException:
            logger.warning("GitHub search timed out for query=%r", full_query)
            return [], "github:timeout"
        except httpx.HTTPError as exc:
            logger.warning("GitHub search HTTP error for query=%r: %s", full_query, exc)
            return [], "github:network_error"

        if response.status_code in (403, 429):
            logger.warning("GitHub search rate-limited (%d)", response.status_code)
            return [], f"github:rate_limited({response.status_code})"
        if response.status_code == 404:
            return [], None
        if response.status_code >= 400:
            logger.warning("GitHub search failed (%d)", response.status_code)
            return [], f"github:http_{response.status_code}"

        try:
            payload = response.json()
        except ValueError:
            return [], "github:invalid_json"

        raw_items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(raw_items, list):
            return [], None

        candidates: list[RepoCandidate] = []
        for raw_item in raw_items:
            if isinstance(raw_item, dict):
                parsed = _parse_repo_item(raw_item)
                if parsed is not None:
                    candidates.append(parsed)
        return candidates, None

    async def search_repositories(
        self,
        query: str,
        stack: str | None = None,
        per_page: int = 8,
        include_archived: bool = False,
        max_age_days: int | None = None,
        now: datetime | None = None,
    ) -> tuple[list[RepoCandidate], str | None]:
        """Search GitHub repositories with metadata-focused relevance and broad fallback."""
        strict_query = self._build_search_query(
            query,
            stack,
            restrict_metadata=True,
            include_archived=include_archived,
            max_age_days=max_age_days,
            now=now,
        )
        cache_key = make_cache_key("gh_search_v2", strict_query, str(per_page))

        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if isinstance(cached, list):
                return [RepoCandidate.model_validate(item) for item in cached], None

        candidates, warn = await self._execute_search(strict_query, per_page)
        if warn is not None:
            return [], warn

        # If metadata-restricted search returned zero results, fall back to full-text search.
        if not candidates:
            broad_query = self._build_search_query(
                query,
                stack,
                restrict_metadata=False,
                include_archived=include_archived,
                max_age_days=max_age_days,
                now=now,
            )
            if broad_query != strict_query:
                candidates, warn = await self._execute_search(broad_query, per_page)
                if warn is not None:
                    return [], warn

        if self._cache is not None:
            self._cache.set(
                cache_key, [c.model_dump(mode="json") for c in candidates]
            )

        return candidates, None

    async def get_repo(
        self, full_name: str
    ) -> tuple[RepoCandidate | None, str | None]:
        """Fetch and cache full GitHub repository metadata for a specific owner/repo slug."""
        slug = full_name.strip().strip("/")
        cache_key = make_cache_key("gh_repo", slug.lower())
        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if isinstance(cached, dict):
                if cached.get("_not_found"):
                    return None, None
                return RepoCandidate.model_validate(cached), None

        url = f"{self._settings.github_api_base.rstrip('/')}/repos/{slug}"
        try:
            response = await self._client.get(
                url,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
        except httpx.TimeoutException:
            logger.warning("GitHub get_repo timed out for %s", slug)
            return None, "github_repo:timeout"
        except httpx.HTTPError as exc:
            logger.warning("GitHub get_repo HTTP error for %s: %s", slug, exc)
            return None, "github_repo:network_error"

        if response.status_code == 404:
            if self._cache is not None:
                self._cache.set(cache_key, {"_not_found": True})
            return None, None
        if response.status_code in (403, 429):
            return None, f"github_repo:rate_limited({response.status_code})"
        if response.status_code >= 400:
            return None, f"github_repo:http_{response.status_code}"

        try:
            payload = response.json()
        except ValueError:
            return None, "github_repo:invalid_json"

        candidate = _parse_repo_item(payload) if isinstance(payload, dict) else None
        if candidate is not None and self._cache is not None:
            self._cache.set(cache_key, candidate.model_dump(mode="json"))
        return candidate, None

    async def probe_root_hygiene(
        self, full_name: str
    ) -> tuple[RepoHygiene, str | None]:
        """Probe repository root directory entries for Dockerfile/CI/manifest signals."""
        cache_key = make_cache_key("gh_root", full_name)
        if self._cache is not None:
            cached = self._cache.get(cache_key)
            if isinstance(cached, dict):
                return RepoHygiene.model_validate(cached), None

        url = f"{self._settings.github_api_base.rstrip('/')}/repos/{full_name}/contents"
        try:
            response = await self._client.get(
                url,
                headers=self._headers(),
                timeout=self._settings.http_timeout_seconds,
            )
        except httpx.TimeoutException:
            logger.warning("GitHub root probe timed out for %s", full_name)
            return RepoHygiene(), "github_root:timeout"
        except httpx.HTTPError as exc:
            logger.warning("GitHub root probe error for %s: %s", full_name, exc)
            return RepoHygiene(), "github_root:network_error"

        if response.status_code == 404:
            empty = RepoHygiene()
            if self._cache is not None:
                self._cache.set(cache_key, empty.model_dump(mode="json"))
            return empty, None
        if response.status_code in (403, 429):
            return RepoHygiene(), f"github_root:rate_limited({response.status_code})"
        if response.status_code >= 400:
            return RepoHygiene(), f"github_root:http_{response.status_code}"

        try:
            payload = response.json()
        except ValueError:
            return RepoHygiene(), "github_root:invalid_json"

        names = (
            [
                str(entry["name"])
                for entry in payload
                if isinstance(entry, dict) and entry.get("name")
            ]
            if isinstance(payload, list)
            else []
        )

        hygiene = _classify_root_files(names)
        if self._cache is not None:
            self._cache.set(cache_key, hygiene.model_dump(mode="json"))
        return hygiene, None
