"""Async Semaphore-bounded audit orchestrator with SQLite cache integration."""

from __future__ import annotations

import asyncio
import logging
import math
import re
from datetime import datetime, timezone

import httpx

from copyrepo.cache import SQLiteCache
from copyrepo.config import Settings
from copyrepo.formatter import format_audit_markdown
from copyrepo.models import (
    AuditRequest,
    AuditResult,
    CapabilityTarget,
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


def _target_tokens(target: CapabilityTarget) -> set[str]:
    raw = f"{target.name} {' '.join(target.queries)}".lower()
    return {tok for tok in re.split(r"[^a-z0-9._-]+", raw) if len(tok) >= 2}


def _pre_rank_score(
    repo: RepoCandidate,
    *,
    now_utc: datetime,
    max_age_days: int,
    target_tokens: set[str],
) -> float:
    if repo.pushed_at is not None:
        aware = (
            repo.pushed_at.replace(tzinfo=timezone.utc)
            if repo.pushed_at.tzinfo is None
            else repo.pushed_at.astimezone(timezone.utc)
        )
        age_days = max(0, (now_utc - aware).days)
    else:
        age_days = 9999
    recency_norm = max(0.0, 1.0 - (age_days / max(max_age_days, 1)))
    star_norm = min(1.0, math.log10(max(repo.stars, 0) + 1) / 5.0)
    haystack = f"{repo.full_name} {repo.description or ''} {' '.join(repo.topics)}".lower()
    domain_hit = 1.0 if any(tok in haystack for tok in target_tokens) else 0.0
    return (0.50 * recency_norm) + (0.35 * star_norm) + (0.15 * domain_hit)


def _pre_rank_key(
    repo: RepoCandidate,
    *,
    now_utc: datetime,
    max_age_days: int,
    target_tokens: set[str],
) -> tuple[float, int]:
    return (
        _pre_rank_score(
            repo,
            now_utc=now_utc,
            max_age_days=max_age_days,
            target_tokens=target_tokens,
        ),
        repo.stars,
    )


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
                query: str,
                per_page: int,
                max_age_days: int | None,
            ) -> tuple[list[RepoCandidate], str | None]:
                async with semaphore:
                    return await gh.search_repositories(
                        query,
                        stack=request.stack,
                        per_page=per_page,
                        include_archived=request.include_archived,
                        max_age_days=max_age_days,
                        now=ref_now,
                        profile=request.profile,
                    )

            async def _bounded_discover(
                queries: list[str],
            ) -> list[dict[str, object]]:
                async with semaphore:
                    return await eco.discover_packages(queries, request.stack)

            async def _bounded_get_repo(
                full_name: str,
            ) -> tuple[RepoCandidate | None, str | None]:
                async with semaphore:
                    return await gh.get_repo(full_name)

            per_page = max(6, request.top_k * 3)
            enrichment_cap = max(request.top_k * 2, 5)

            # Phase 1: Discover candidates across GitHub (fresh) + ecosyste.ms registry concurrently.
            search_tasks: list[
                tuple[str, asyncio.Task[tuple[list[RepoCandidate], str | None]]]
            ] = []
            discover_tasks: list[
                tuple[str, asyncio.Task[list[dict[str, object]]]]
            ] = []
            for target in request.targets:
                per_target_warnings[target.name] = []
                for query in target.queries:
                    task = asyncio.create_task(
                        _bounded_search(query, per_page, request.max_age_days)
                    )
                    search_tasks.append((target.name, task))
                discover_tasks.append(
                    (target.name, asyncio.create_task(_bounded_discover(target.queries)))
                )

            raw_by_target: dict[str, dict[str, RepoCandidate]] = {
                target.name: {} for target in request.targets
            }
            used_stale_fallback: dict[str, bool] = {
                target.name: False for target in request.targets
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

            # Single stale fallback per target if fresh GitHub search returned 0 items.
            fallback_tasks: list[
                tuple[str, asyncio.Task[tuple[list[RepoCandidate], str | None]]]
            ] = []
            for target in request.targets:
                if not raw_by_target[target.name]:
                    used_stale_fallback[target.name] = True
                    for query in target.queries:
                        fallback_tasks.append(
                            (
                                target.name,
                                asyncio.create_task(_bounded_search(query, per_page, None)),
                            )
                        )
            for target_name, task in fallback_tasks:
                repos, warn = await task
                if warn:
                    per_target_warnings[target_name].append(warn)
                    all_warnings.append(warn)
                bucket = raw_by_target[target_name]
                for repo in repos:
                    key = repo.full_name.lower()
                    if key not in bucket or repo.stars > bucket[key].stars:
                        bucket[key] = repo

            # Collect registry-discovered slugs and hydrate missing repos via GitHub get_repo().
            prefetched_pkg_map: dict[str, PackageMetrics] = {}
            target_discovered_slugs: dict[str, list[str]] = {
                target.name: [] for target in request.targets
            }
            slugs_to_hydrate: dict[str, str] = {}

            for target_name, dtask in discover_tasks:
                discovered_items = await dtask
                bucket = raw_by_target[target_name]
                for item in discovered_items:
                    full_name = str(item.get("full_name") or "").strip()
                    if not full_name:
                        continue
                    key = full_name.lower()
                    pkg_obj = item.get("package")
                    if isinstance(pkg_obj, PackageMetrics):
                        prefetched_pkg_map[key] = pkg_obj
                    target_discovered_slugs[target_name].append(full_name)
                    if key not in bucket and key not in slugs_to_hydrate:
                        slugs_to_hydrate[key] = full_name

            if slugs_to_hydrate:
                hydrate_keys = list(slugs_to_hydrate.keys())
                hydrate_results = await asyncio.gather(
                    *(_bounded_get_repo(slugs_to_hydrate[k]) for k in hydrate_keys)
                )
                hydrated_repos: dict[str, RepoCandidate] = {}
                for key, (repo_obj, warn) in zip(hydrate_keys, hydrate_results):
                    if warn:
                        all_warnings.append(warn)
                    if repo_obj is not None:
                        hydrated_repos[key] = repo_obj

                for target_name, slugs in target_discovered_slugs.items():
                    bucket = raw_by_target[target_name]
                    for slug in slugs:
                        key = slug.lower()
                        if key not in bucket and key in hydrated_repos:
                            bucket[key] = hydrated_repos[key]

            # Filter and cap candidates per target before enrichment to conserve rate limits.
            unique_repos_to_enrich: dict[str, RepoCandidate] = {}
            for target in request.targets:
                deduped = list(raw_by_target[target.name].values())
                per_target_evaluated[target.name] = len(deduped)
                filtered = [
                    r
                    for r in deduped
                    if passes_hard_filters(
                        r,
                        request,
                        now=ref_now,
                        used_stale_fallback=used_stale_fallback[target.name],
                    )
                ]
                tokens = _target_tokens(target)
                filtered.sort(
                    key=lambda r: _pre_rank_key(
                        r,
                        now_utc=ref_now,
                        max_age_days=request.max_age_days,
                        target_tokens=tokens,
                    ),
                    reverse=True,
                )
                shortlist = filtered[:enrichment_cap]
                per_target_candidates[target.name] = shortlist
                for repo in shortlist:
                    unique_repos_to_enrich[repo.full_name.lower()] = repo

            # Phase 2: Enrich each unique candidate once across GitHub root + ecosyste.ms + deps.dev.
            async def _enrich_repo(
                repo: RepoCandidate,
            ) -> tuple[str, RepoHygiene, PackageMetrics, SecurityMetrics, list[str]]:
                local_warnings: list[str] = []
                repo_key = repo.full_name.lower()

                async def _probe_root() -> tuple[RepoHygiene, str | None]:
                    async with semaphore:
                        return await gh.probe_root_hygiene(repo.full_name)

                async def _lookup_pkg() -> tuple[PackageMetrics, str | None]:
                    if repo_key in prefetched_pkg_map:
                        return prefetched_pkg_map[repo_key], None
                    async with semaphore:
                        return await eco.lookup_package(
                            repo.full_name, repo.html_url, stack=request.stack
                        )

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

                return repo_key, hygiene, pkg, sec, local_warnings

            enrichment_results = await asyncio.gather(
                *(_enrich_repo(repo) for repo in unique_repos_to_enrich.values())
            )

            enriched_map: dict[
                str, tuple[RepoHygiene, PackageMetrics, SecurityMetrics]
            ] = {}
            for repo_key, hygiene, pkg, sec, warns in enrichment_results:
                enriched_map[repo_key] = (hygiene, pkg, sec)
                all_warnings.extend(warns)

            # Phase 3: Score, select preliminary top_k finalists, enrich ONLY finalists
            # with extra trust signals (contributors, subscribers, latest release), then re-score.
            prelim_by_target: dict[str, list[RepoCandidate]] = {}
            finalists_to_enrich: dict[str, RepoCandidate] = {}

            for target in request.targets:
                prelim_scored = []
                for repo in per_target_candidates[target.name]:
                    hygiene, pkg, sec = enriched_map[repo.full_name.lower()]
                    enriched_repo = repo.model_copy(update={"hygiene": hygiene})
                    prelim_scored.append(
                        score_candidate(
                            target_name=target.name,
                            repo=enriched_repo,
                            security=sec,
                            package=pkg,
                            request=request,
                            now=ref_now,
                            queries=target.queries,
                        )
                    )
                prelim_top = rank_candidates(prelim_scored, top_k=request.top_k)
                prelim_by_target[target.name] = [item.repo for item in prelim_top]
                for item in prelim_top:
                    rkey = item.repo.full_name.lower()
                    finalists_to_enrich[rkey] = item.repo

            async def _enrich_finalist(
                repo: RepoCandidate,
            ) -> tuple[str, int | None, int | None, datetime | None, bool, list[str]]:
                local_w: list[str] = []
                rkey = repo.full_name.lower()
                _, pkg, _ = enriched_map[rkey]

                async def _get_contrib() -> tuple[int | None, str | None]:
                    async with semaphore:
                        return await gh.fetch_contributors_count(repo.full_name)

                async def _get_subs() -> tuple[int | None, str | None]:
                    if repo.subscribers_count is not None:
                        return repo.subscribers_count, None
                    async with semaphore:
                        full_repo, w_repo = await gh.get_repo(repo.full_name)
                    return (full_repo.subscribers_count if full_repo else None), w_repo

                async def _get_rel() -> tuple[tuple[datetime | None, bool], str | None]:
                    if pkg.latest_release_at is not None and request.profile != "app":
                        return (pkg.latest_release_at, False), None
                    async with semaphore:
                        return await gh.fetch_latest_release(repo.full_name)

                (contribs, wc), (subs, ws), ((rel_dt, has_assets), wr) = await asyncio.gather(
                    _get_contrib(), _get_subs(), _get_rel()
                )
                for w in (wc, ws, wr):
                    if w:
                        local_w.append(w)
                return rkey, contribs, subs, rel_dt, has_assets, local_w

            finalist_extras: dict[str, tuple[int | None, int | None, datetime | None, bool]] = {}
            if finalists_to_enrich:
                extra_results = await asyncio.gather(
                    *(_enrich_finalist(r) for r in finalists_to_enrich.values())
                )
                for rkey, contribs, subs, rel_dt, has_assets, fw in extra_results:
                    finalist_extras[rkey] = (contribs, subs, rel_dt, has_assets)
                    all_warnings.extend(fw)

            target_results: list[TargetAuditResult] = []
            for target in request.targets:
                final_scored = []
                for repo in prelim_by_target[target.name]:
                    rkey = repo.full_name.lower()
                    hygiene, pkg, sec = enriched_map[rkey]
                    contribs, subs, rel_dt, has_assets = finalist_extras.get(
                        rkey, (None, repo.subscribers_count, None, False)
                    )
                    updated_repo = repo.model_copy(
                        update={
                            "hygiene": hygiene,
                            "contributors_count": contribs,
                            "subscribers_count": subs,
                            "has_release_assets": has_assets,
                        }
                    )
                    updated_pkg = (
                        pkg.model_copy(update={"latest_release_at": rel_dt})
                        if (pkg.latest_release_at is None and rel_dt is not None)
                        else pkg
                    )
                    final_scored.append(
                        score_candidate(
                            target_name=target.name,
                            repo=updated_repo,
                            security=sec,
                            package=updated_pkg,
                            request=request,
                            now=ref_now,
                            queries=target.queries,
                        )
                    )

                top_repos = rank_candidates(final_scored, top_k=request.top_k)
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
