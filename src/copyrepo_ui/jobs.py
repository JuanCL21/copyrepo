"""Single-flight async AuditJobManager with real task cancellation and SSE event fan-out."""

from __future__ import annotations

import asyncio
import collections
import contextlib
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from copyrepo.config import Settings
from copyrepo.models import AuditRequest, AuditResult
from copyrepo.pipeline import run_audit
from copyrepo.security import ScanReport, scan_repository_async

from copyrepo_ui.core_adapter import enrich_result_for_ui, enrich_scan_for_ui
from copyrepo_ui.credentials import (
    KeyringBackend,
    build_effective_settings,
    default_keyring_backend,
)
from copyrepo_ui.messages import MESSAGES
from copyrepo_ui.workspace import WorkspaceStore

AuditRunnerFn = Callable[[AuditRequest, Settings], Awaitable[AuditResult]]
ScanRunnerFn = Callable[[str, Settings, bool, bool], Awaitable[ScanReport]]

_TERMINAL_STATES = frozenset({"completed", "cancelled", "failed"})
_MAX_RETAINED_JOBS = 20


class AuditConflictError(RuntimeError):
    """Raised when an audit is requested while another audit is still running."""


class AuditNotFoundError(KeyError):
    """Raised when an unknown job_id is queried or cancelled."""


async def _default_audit_runner(request: AuditRequest, settings: Settings) -> AuditResult:
    return await run_audit(request, settings=settings)


async def _default_scan_runner(
    url: str,
    settings: Settings,
    use_defender: bool,
    use_guarddog: bool,
) -> ScanReport:
    return await scan_repository_async(
        url,
        settings=settings,
        use_defender=use_defender,
        use_guarddog=use_guarddog,
    )


@dataclass
class AuditJob:
    job_id: str
    kind: str = "audit"
    request: AuditRequest | None = None
    scan_url: str | None = None
    use_defender: bool = False
    use_guarddog: bool = False
    status: str = "running"
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    started_monotonic: float = field(default_factory=time.perf_counter)
    finished_monotonic: float | None = None
    history_id: str | None = None
    enriched_result: dict[str, Any] | None = None
    raw_scan_report: ScanReport | None = None
    error_detail: str | None = None
    task: asyncio.Task[None] | None = None
    subscribers: set[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=set)

    @property
    def is_terminal(self) -> bool:
        return self.status in _TERMINAL_STATES

    @property
    def elapsed_ms(self) -> int:
        end = (
            self.finished_monotonic
            if self.finished_monotonic is not None
            else time.perf_counter()
        )
        return max(0, int((end - self.started_monotonic) * 1000))

    def snapshot(self, *, include_result: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "kind": self.kind,
            "status": self.status,
            "started_at": self.started_at,
            "elapsed_ms": self.elapsed_ms,
            "stack": self.request.stack if self.request else None,
            "targets": (
                [
                    {"name": t.name, "queries": list(t.queries)}
                    for t in self.request.targets
                ]
                if self.request
                else []
            ),
            "scan_url": self.scan_url,
            "history_id": self.history_id,
            "error": self.error_detail,
        }
        if include_result and self.enriched_result is not None:
            payload["data"] = self.enriched_result
        return payload


class AuditJobManager:
    """Enforces single active audit at a time, streams SSE progress, and supports cancel."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        workspace: WorkspaceStore | None = None,
        audit_runner: AuditRunnerFn | None = None,
        scan_runner: ScanRunnerFn | None = None,
        heartbeat_seconds: float = 0.4,
        dotenv_path: Path | None = None,
        keyring_backend: KeyringBackend | None = None,
    ) -> None:
        self._settings = settings or Settings.from_env(dotenv_path=dotenv_path)
        self._workspace = workspace or WorkspaceStore()
        self._runner: AuditRunnerFn = audit_runner or _default_audit_runner
        self._scan_runner: ScanRunnerFn = scan_runner or _default_scan_runner
        self._heartbeat_seconds = max(0.05, heartbeat_seconds)
        self._dotenv_path = dotenv_path
        self._keyring: KeyringBackend = (
            keyring_backend if keyring_backend is not None else default_keyring_backend()
        )
        self._lock = asyncio.Lock()
        self._active_job: AuditJob | None = None
        self._jobs: collections.OrderedDict[str, AuditJob] = collections.OrderedDict()

    @property
    def active_job(self) -> AuditJob | None:
        job = self._active_job
        if job is not None and not job.is_terminal:
            return job
        return None

    def get_job(self, job_id: str) -> AuditJob:
        clean = (job_id or "").strip()
        job = self._jobs.get(clean)
        if job is None:
            raise AuditNotFoundError(MESSAGES["audit_not_found"])
        return job

    def _broadcast(self, job: AuditJob, event: dict[str, Any] | None) -> None:
        for queue in list(job.subscribers):
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(event)

    async def start_audit(self, request: AuditRequest) -> AuditJob:
        async with self._lock:
            if self._active_job is not None and not self._active_job.is_terminal:
                raise AuditConflictError(MESSAGES["audit_conflict"])

            job_id = uuid.uuid4().hex[:12]
            job = AuditJob(job_id=job_id, kind="audit", request=request)
            self._jobs[job_id] = job
            while len(self._jobs) > _MAX_RETAINED_JOBS:
                oldest_id, oldest_job = next(iter(self._jobs.items()))
                if not oldest_job.is_terminal:
                    break
                self._jobs.pop(oldest_id, None)

            self._active_job = job
            job.task = asyncio.create_task(
                self._execute_job(job), name=f"copyrepo-audit-{job_id}"
            )
            return job

    async def start_scan(
        self,
        url: str,
        *,
        use_defender: bool = False,
        use_guarddog: bool = False,
    ) -> AuditJob:
        async with self._lock:
            if self._active_job is not None and not self._active_job.is_terminal:
                raise AuditConflictError(MESSAGES["audit_conflict"])

            job_id = uuid.uuid4().hex[:12]
            job = AuditJob(
                job_id=job_id,
                kind="scan",
                scan_url=url,
                use_defender=bool(use_defender),
                use_guarddog=bool(use_guarddog),
            )
            self._jobs[job_id] = job
            while len(self._jobs) > _MAX_RETAINED_JOBS:
                oldest_id, oldest_job = next(iter(self._jobs.items()))
                if not oldest_job.is_terminal:
                    break
                self._jobs.pop(oldest_id, None)

            self._active_job = job
            job.task = asyncio.create_task(
                self._execute_scan(job), name=f"copyrepo-scan-{job_id}"
            )
            return job

    async def _heartbeat_loop(self, job: AuditJob) -> None:
        while not job.is_terminal:
            await asyncio.sleep(self._heartbeat_seconds)
            if not job.is_terminal:
                self._broadcast(
                    job,
                    {
                        "event": "progress",
                        "data": {
                            "job_id": job.job_id,
                            "kind": job.kind,
                            "status": "running",
                            "elapsed_ms": job.elapsed_ms,
                            "targets_count": len(job.request.targets) if job.request else 1,
                        },
                    },
                )

    async def _execute_scan(self, job: AuditJob) -> None:
        heartbeat = asyncio.create_task(self._heartbeat_loop(job))
        self._broadcast(
            job,
            {
                "event": "started",
                "data": job.snapshot(include_result=False),
            },
        )
        try:
            effective_settings, _ = build_effective_settings(
                self._settings,
                workspace=self._workspace,
                dotenv_path=self._dotenv_path,
                keyring_backend=self._keyring,
            )
            assert job.scan_url is not None
            report = await self._scan_runner(
                job.scan_url,
                effective_settings,
                job.use_defender,
                job.use_guarddog,
            )
            hist_entry = self._workspace.record_scan(report)
            enriched = enrich_scan_for_ui(report, settings=effective_settings)
            job.finished_monotonic = time.perf_counter()
            job.history_id = hist_entry["id"]
            job.raw_scan_report = report
            job.enriched_result = enriched
            job.status = "completed"
            self._broadcast(
                job,
                {
                    "event": "completed",
                    "data": job.snapshot(include_result=True),
                },
            )
        except asyncio.CancelledError:
            job.finished_monotonic = time.perf_counter()
            job.status = "cancelled"
            job.error_detail = MESSAGES["audit_cancelled"]
            self._broadcast(
                job,
                {
                    "event": "cancelled",
                    "data": job.snapshot(include_result=False),
                },
            )
            raise
        except Exception as exc:
            job.finished_monotonic = time.perf_counter()
            job.status = "failed"
            job.error_detail = str(exc)
            self._broadcast(
                job,
                {
                    "event": "failed",
                    "data": job.snapshot(include_result=False),
                },
            )
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await heartbeat
            if self._active_job is job:
                self._active_job = None
            self._broadcast(job, None)

    async def _execute_job(self, job: AuditJob) -> None:
        heartbeat = asyncio.create_task(self._heartbeat_loop(job))
        self._broadcast(
            job,
            {
                "event": "started",
                "data": job.snapshot(include_result=False),
            },
        )
        try:
            effective_settings, _ = build_effective_settings(
                self._settings,
                workspace=self._workspace,
                dotenv_path=self._dotenv_path,
                keyring_backend=self._keyring,
            )
            result = await self._runner(job.request, effective_settings)
            hist_entry = self._workspace.record_audit(result)
            enriched = enrich_result_for_ui(result, settings=effective_settings)
            job.finished_monotonic = time.perf_counter()
            job.history_id = hist_entry["id"]
            job.enriched_result = enriched
            job.status = "completed"
            self._broadcast(
                job,
                {
                    "event": "completed",
                    "data": job.snapshot(include_result=True),
                },
            )
        except asyncio.CancelledError:
            job.finished_monotonic = time.perf_counter()
            job.status = "cancelled"
            job.error_detail = MESSAGES["audit_cancelled"]
            self._broadcast(
                job,
                {
                    "event": "cancelled",
                    "data": job.snapshot(include_result=False),
                },
            )
            raise
        except Exception as exc:
            job.finished_monotonic = time.perf_counter()
            job.status = "failed"
            job.error_detail = str(exc)
            self._broadcast(
                job,
                {
                    "event": "failed",
                    "data": job.snapshot(include_result=False),
                },
            )
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await heartbeat
            if self._active_job is job:
                self._active_job = None
            self._broadcast(job, None)

    async def cancel_job(self, job_id: str) -> AuditJob:
        job = self.get_job(job_id)
        if not job.is_terminal and job.task is not None and not job.task.done():
            job.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await job.task
        return job

    async def shutdown(self) -> None:
        """Cancel any active audit task cleanly before server shutdown / Ctrl+C."""
        job = self._active_job
        if job is not None and not job.is_terminal and job.task is not None:
            job.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await job.task

    async def subscribe(self, job_id: str) -> AsyncIterator[dict[str, Any]]:
        """Yield SSE events for *job_id* until it reaches a terminal state."""
        job = self.get_job(job_id)
        if job.is_terminal:
            yield {
                "event": job.status,
                "data": job.snapshot(include_result=(job.status == "completed")),
            }
            return

        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=64)
        job.subscribers.add(queue)
        try:
            yield {
                "event": "started",
                "data": job.snapshot(include_result=False),
            }
            if job.is_terminal:
                yield {
                    "event": job.status,
                    "data": job.snapshot(include_result=(job.status == "completed")),
                }
                return

            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
                if item.get("event") in _TERMINAL_STATES:
                    break
        finally:
            job.subscribers.discard(queue)
