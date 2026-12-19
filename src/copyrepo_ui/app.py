"""Local Starlette ASGI application exposing CopyRepo core to the human workbench UI."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sse_starlette.sse import EventSourceResponse
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp

from copyrepo.config import Settings
from copyrepo.models import AuditRequest, AuditResult

from copyrepo_ui.core_adapter import (
    enrich_result_for_ui,
    inspect_cache_status,
    inspect_core_capabilities,
    inspect_env_status,
    purge_expired_cache,
    render_exports,
    run_doctor_checks,
)
from copyrepo_ui.jobs import (
    AuditConflictError,
    AuditJobManager,
    AuditNotFoundError,
    AuditRunnerFn,
)
from copyrepo_ui.messages import MESSAGES
from copyrepo_ui.security import LoopbackSecurityMiddleware
from copyrepo_ui.workspace import WorkspaceStore


def _static_dir() -> Path:
    return Path(__file__).resolve().parent / "static"


async def _read_json(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        return {}
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("JSON object expected.")
    return parsed


def create_app(
    *,
    settings: Settings | None = None,
    workspace: WorkspaceStore | None = None,
    job_manager: AuditJobManager | None = None,
    audit_runner: AuditRunnerFn | None = None,
    dotenv_path: Path | None = None,
) -> ASGIApp:
    """Create the loopback-secured ASGI application (zero CORS headers)."""
    cfg = settings or Settings.from_env(dotenv_path=dotenv_path)
    store = workspace or WorkspaceStore()
    jobs = job_manager or AuditJobManager(
        settings=cfg,
        workspace=store,
        audit_runner=audit_runner,
    )

    @contextlib.asynccontextmanager
    async def _lifespan(_app: Starlette) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await jobs.shutdown()

    async def get_meta(_request: Request) -> JSONResponse:
        active = jobs.active_job
        return JSONResponse(
            {
                "capabilities": inspect_core_capabilities(),
                "defaults": store.get_defaults(),
                "env": inspect_env_status(cfg, dotenv_path=dotenv_path),
                "cache": inspect_cache_status(cfg),
                "active_job": active.snapshot(include_result=False) if active else None,
            }
        )

    async def post_audit(request: Request) -> JSONResponse:
        try:
            payload = await _read_json(request)
            audit_req = AuditRequest.model_validate(payload)
        except (ValueError, ValidationError) as exc:
            return JSONResponse(
                {"detail": MESSAGES["invalid_payload"], "errors": str(exc)},
                status_code=422,
            )

        try:
            job = await jobs.start_audit(audit_req)
        except AuditConflictError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=409)

        return JSONResponse(job.snapshot(include_result=False), status_code=202)

    async def get_audit(request: Request) -> JSONResponse:
        job_id = str(request.path_params.get("job_id", ""))
        try:
            job = jobs.get_job(job_id)
        except AuditNotFoundError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=404)
        return JSONResponse(job.snapshot(include_result=True))

    async def stream_audit_events(request: Request) -> JSONResponse | EventSourceResponse:
        job_id = str(request.path_params.get("job_id", ""))
        try:
            jobs.get_job(job_id)
        except AuditNotFoundError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=404)

        async def _event_gen() -> AsyncIterator[dict[str, str]]:
            async for item in jobs.subscribe(job_id):
                yield {
                    "event": str(item.get("event", "message")),
                    "data": json.dumps(item.get("data", {}), ensure_ascii=False),
                }

        return EventSourceResponse(_event_gen())

    async def cancel_audit(request: Request) -> JSONResponse:
        job_id = str(request.path_params.get("job_id", ""))
        try:
            job = await jobs.cancel_job(job_id)
        except AuditNotFoundError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=404)
        return JSONResponse(job.snapshot(include_result=False))

    async def post_export(request: Request) -> JSONResponse:
        try:
            payload = await _read_json(request)
            raw_audit = payload.get("audit", payload)
            audit_res = AuditResult.model_validate(raw_audit)
        except (ValueError, ValidationError) as exc:
            return JSONResponse(
                {"detail": MESSAGES["invalid_payload"], "errors": str(exc)},
                status_code=422,
            )
        return JSONResponse(render_exports(audit_res, settings=cfg))

    async def list_history(_request: Request) -> JSONResponse:
        return JSONResponse({"items": store.list_history(include_results=False)})

    async def get_history_item(request: Request) -> JSONResponse:
        entry_id = str(request.path_params.get("entry_id", ""))
        entry = store.get_history_entry(entry_id)
        if entry is None:
            return JSONResponse(
                {"detail": MESSAGES["history_not_found"]}, status_code=404
            )
        result_obj = AuditResult.model_validate(entry["result"])
        return JSONResponse(
            {
                "id": entry["id"],
                "created_at": entry["created_at"],
                "data": enrich_result_for_ui(result_obj, settings=cfg),
            }
        )

    async def delete_history_item(request: Request) -> JSONResponse:
        entry_id = str(request.path_params.get("entry_id", ""))
        if not store.delete_history_entry(entry_id):
            return JSONResponse(
                {"detail": MESSAGES["history_not_found"]}, status_code=404
            )
        return JSONResponse({"deleted": True, "id": entry_id})

    async def get_shortlist(_request: Request) -> JSONResponse:
        return JSONResponse({"items": store.list_shortlist()})

    async def post_shortlist(request: Request) -> JSONResponse:
        try:
            payload = await _read_json(request)
            scored_raw = payload.get("scored_repo")
            note = str(payload.get("note") or "")
            if not isinstance(scored_raw, dict):
                raise ValueError("scored_repo object required.")
            saved = store.upsert_shortlist(scored_raw, note=note)
        except (ValueError, ValidationError) as exc:
            return JSONResponse(
                {"detail": MESSAGES["invalid_payload"], "errors": str(exc)},
                status_code=422,
            )
        return JSONResponse(saved)

    async def delete_shortlist_item(request: Request) -> JSONResponse:
        repo_name = request.query_params.get("repo", "").strip()
        if not repo_name:
            with contextlib.suppress(ValueError):
                body = await _read_json(request)
                repo_name = str(body.get("full_name") or "").strip()
        if not store.delete_shortlist(repo_name):
            return JSONResponse(
                {"detail": MESSAGES["shortlist_not_found"]}, status_code=404
            )
        return JSONResponse({"deleted": True, "full_name": repo_name})

    async def put_defaults(request: Request) -> JSONResponse:
        try:
            payload = await _read_json(request)
            updated = store.update_defaults(payload)
        except (ValueError, TypeError) as exc:
            return JSONResponse(
                {"detail": MESSAGES["invalid_payload"], "errors": str(exc)},
                status_code=422,
            )
        return JSONResponse({"defaults": updated})

    async def get_doctor(_request: Request) -> JSONResponse:
        report = await run_doctor_checks(cfg, dotenv_path=dotenv_path)
        return JSONResponse(report)

    async def post_cache_purge(_request: Request) -> JSONResponse:
        purged = purge_expired_cache(cfg)
        return JSONResponse(purged)

    routes = [
        Route("/api/meta", get_meta, methods=["GET"]),
        Route("/api/audits", post_audit, methods=["POST"]),
        Route("/api/audits/{job_id}", get_audit, methods=["GET"]),
        Route("/api/audits/{job_id}/events", stream_audit_events, methods=["GET"]),
        Route("/api/audits/{job_id}/cancel", cancel_audit, methods=["POST"]),
        Route("/api/export", post_export, methods=["POST"]),
        Route("/api/history", list_history, methods=["GET"]),
        Route("/api/history/{entry_id}", get_history_item, methods=["GET"]),
        Route("/api/history/{entry_id}", delete_history_item, methods=["DELETE"]),
        Route("/api/shortlist", get_shortlist, methods=["GET"]),
        Route("/api/shortlist", post_shortlist, methods=["POST"]),
        Route("/api/shortlist", delete_shortlist_item, methods=["DELETE"]),
        Route("/api/defaults", put_defaults, methods=["PUT"]),
        Route("/api/doctor", get_doctor, methods=["GET"]),
        Route("/api/cache/purge", post_cache_purge, methods=["POST"]),
        Mount(
            "/",
            app=StaticFiles(directory=str(_static_dir()), html=True, check_dir=False),
            name="static",
        ),
    ]

    starlette_app = Starlette(debug=False, routes=routes, lifespan=_lifespan)
    starlette_app.state.job_manager = jobs
    starlette_app.state.workspace = store
    starlette_app.state.settings = cfg
    return LoopbackSecurityMiddleware(starlette_app)
