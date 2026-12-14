"""Async Semaphore-bounded audit orchestrator with SQLite cache integration."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

import httpx

from copyrepo.cache import SQLiteCache
from copyrepo.config import Settings
from copyrepo.formatter import format_audit_markdown
from copyrepo.models import (
    AuditRequest,
    AuditResult,
    PackageMetrics,
    RepoCandidate,
    RepoHygiene,
    SecurityMetrics,
    TargetAuditResult,
)
from copyrepo.providers import (
    DepsDevProvider,
    EcosystemsProvider,
    GitHubProvider,
)
from copyrepo.scoring import (
    passes_hard_filters,
    rank_candidates,
    score_candidate,
)

logger = logging.getLogger("copyrepo.pipeline")


def _pre_rank_key(repo: RepoCandidate) -> tuple[int, float]:
    ts = repo.pushed_at.timestamp() if repo.pushed_at else 0.0
    return (repo.stars, ts)


async def run_audit(
    request: AuditRequest,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
    now: datetime | None = None,
) -> AuditResult:
    """Execute a deterministic multi-target repository audit end-to-end."""
    cfg = settings or Settings.from_env()
    ref_now = now or datetime.now(timezone.utc)
    semaphore = asyncio.Semaphore(cfg.max_concurrency)

    owns_client = client is None
    http_client = client or httpx.AsyncClient(
        timeout=cfg.http_timeout_seconds,
        follow_redirects=True,
    )

    with SQLiteCache(
        cfg.cache_path,
        default_ttl_seconds=cfg.cache_ttl_seconds,
        enabled=request.use_cache,
    ) as cache:
        try:
            gh = GitHubProvider(http_client, cfg, cache)
            dd = DepsDevProvider(http_client, cfg, cache)
            eco = EcosystemsProvider(http_client, cfg, cache)

            all_warnings: list[str] = []
            per_target_candidates: dict[str, list[RepoCandidate]] = {}
            per_target_warnings: dict[str, list[str]] = {}
            per_target_evaluated: dict[str, int] = {}

            async def _bounded_search(
                query: str, per_page: int
            ) -> tuple[list[RepoCandidate], str | None]:
                async with semaphore:
                    return await gh.search_repositories(
                        query,
                        stack=request.stack,
                        per_page=per_page,
                        include_archived=request.include_archived,
                    )

            per_page = max(6, request.top_k * 3)
            enrichment_cap = max(request.top_k * 2, 5)

            # Phase 1: Discover candidates across all targets & synonym queries concurrently.
            search_tasks: list[
                tuple[str, asyncio.Task[tuple[list[RepoCandidate], str | None]]]
            ] = []
            for target in request.targets:
                per_target_warnings[target.name] = []
                for query in target.queries:
                    task = asyncio.create_task(_bounded_search(query, per_page))
                    search_tasks.append((target.name, task))

            raw_by_target: dict[str, dict[str, RepoCandidate]] = {
                target.name: {} for target in request.targets
            }

            for target_name, task in search_tasks:
                repos, warn = await task
                if warn:
                    per_target_warnings[target_name].append(warn)
                    all_warnings.append(warn)
                bucket = raw_by_target[target_name]
                for repo in repos:
                    key = repo.full_name.lower()
                    if key not in bucket or repo.stars > bucket[key].stars:
                        bucket[key] = repo

            # Filter and cap candidates per target before enrichment to conserve rate limits.
            unique_repos_to_enrich: dict[str, RepoCandidate] = {}
            for target in request.targets:
                deduped = list(raw_by_target[target.name].values())
                per_target_evaluated[target.name] = len(deduped)
                filtered = [r for r in deduped if passes_hard_filters(r, request)]
                filtered.sort(key=_pre_rank_key, reverse=True)
                shortlist = filtered[:enrichment_cap]
                per_target_candidates[target.name] = shortlist
                for repo in shortlist:
                    unique_repos_to_enrich[repo.full_name.lower()] = repo

            # Phase 2: Enrich each unique candidate once across GitHub root + ecosyste.ms + deps.dev.
            async def _enrich_repo(
                repo: RepoCandidate,
            ) -> tuple[str, RepoHygiene, PackageMetrics, SecurityMetrics, list[str]]:
                local_warnings: list[str] = []

                async def _probe_root() -> tuple[RepoHygiene, str | None]:
                    async with semaphore:
                        return await gh.probe_root_hygiene(repo.full_name)

                async def _lookup_pkg() -> tuple[PackageMetrics, str | None]:
                    async with semaphore:
                        return await eco.lookup_package(repo.full_name, repo.html_url)

                (hygiene, w_root), (pkg, w_eco) = await asyncio.gather(
                    _probe_root(), _lookup_pkg()
                )
                if w_root:
                    local_warnings.append(w_root)
                if w_eco:
                    local_warnings.append(w_eco)

                async with semaphore:
                    sec, w_dd = await dd.fetch_security_metrics(
                        repo.full_name,
                        ecosystem=pkg.ecosystem,
                        package_name=pkg.package_name,
                    )
                if w_dd:
                    local_warnings.append(w_dd)

                return repo.full_name.lower(), hygiene, pkg, sec, local_warnings

            enrichment_results = await asyncio.gather(
                *(_enrich_repo(repo) for repo in unique_repos_to_enrich.values())
            )

            enriched_map: dict[
                str, tuple[RepoHygiene, PackageMetrics, SecurityMetrics]
            ] = {}
            for repo_key, hygiene, pkg, sec, warns in enrichment_results:
                enriched_map[repo_key] = (hygiene, pkg, sec)
                all_warnings.extend(warns)

            # Phase 3: Score, rank, and assemble consolidated result.
            target_results: list[TargetAuditResult] = []
            for target in request.targets:
                scored_list = []
                for repo in per_target_candidates[target.name]:
                    hygiene, pkg, sec = enriched_map[repo.full_name.lower()]
                    enriched_repo = repo.model_copy(update={"hygiene": hygiene})
                    scored_list.append(
                        score_candidate(
                            target_name=target.name,
                            repo=enriched_repo,
                            security=sec,
                            package=pkg,
                            request=request,
                            now=ref_now,
                        )
                    )

                top_repos = rank_candidates(scored_list, top_k=request.top_k)
                target_results.append(
                    TargetAuditResult(
                        target_name=target.name,
                        queries_used=list(target.queries),
                        candidates_evaluated=per_target_evaluated[target.name],
                        top_repos=top_repos,
                        warnings=list(dict.fromkeys(per_target_warnings[target.name])),
                    )
                )

            deduped_warnings = list(dict.fromkeys(all_warnings))
            audit_result = AuditResult(
                request=request,
                results=target_results,
                warnings=deduped_warnings,
            )
            audit_result.markdown = format_audit_markdown(
                audit_result, max_chars=cfg.max_output_chars, now=ref_now
            )
            return audit_result
        finally:
            if owns_client:
                await http_client.aclose()
