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
from copyrepo.security import ScanReport, format_scan_human, format_scan_json

from copyrepo_ui.core_adapter import (
    enrich_result_for_ui,
    enrich_scan_for_ui,
    inspect_cache_status,
    inspect_core_capabilities,
    inspect_env_status,
    purge_expired_cache,
    render_exports,
    run_doctor_checks,
    validate_scan_url_strict,
)
from copyrepo_ui.credentials import (
    GitHubNetworkError,
    InvalidGitHubTokenError,
    KEYRING_SERVICE,
    KEYRING_USERNAME,
    KeyringBackend,
    KeyringUnavailableError,
    TokenFormatError,
    default_keyring_backend,
    resolve_credentials,
    validate_github_token_format,
    verify_github_token,
)
from copyrepo_ui.jobs import (
    AuditConflictError,
    AuditJobManager,
    AuditNotFoundError,
    AuditRunnerFn,
    ScanRunnerFn,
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
    scan_runner: ScanRunnerFn | None = None,
    dotenv_path: Path | None = None,
    keyring_backend: KeyringBackend | None = None,
) -> ASGIApp:
    """Create the loopback-secured ASGI application (zero CORS headers)."""
    cfg = settings or Settings.from_env(dotenv_path=dotenv_path)
    store = workspace or WorkspaceStore()
    kr = keyring_backend if keyring_backend is not None else default_keyring_backend()
    jobs = job_manager or AuditJobManager(
        settings=cfg,
        workspace=store,
        audit_runner=audit_runner,
        scan_runner=scan_runner,
        dotenv_path=dotenv_path,
        keyring_backend=kr,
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
                "env": inspect_env_status(
                    cfg,
                    dotenv_path=dotenv_path,
                    workspace=store,
                    keyring_backend=kr,
                ),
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
        if entry.get("kind") == "scan" or ("report" in entry and "result" not in entry):
            report_obj = ScanReport.model_validate(entry["report"])
            return JSONResponse(
                {
                    "id": entry["id"],
                    "kind": "scan",
                    "created_at": entry["created_at"],
                    "data": enrich_scan_for_ui(report_obj, settings=cfg),
                }
            )
        result_obj = AuditResult.model_validate(entry["result"])
        return JSONResponse(
            {
                "id": entry["id"],
                "kind": "audit",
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
        report = await run_doctor_checks(
            cfg,
            dotenv_path=dotenv_path,
            workspace=store,
            keyring_backend=kr,
        )
        return JSONResponse(report)

    async def post_cache_purge(_request: Request) -> JSONResponse:
        purged = purge_expired_cache(cfg)
        return JSONResponse(purged)

    async def post_github_credential(request: Request) -> JSONResponse:
        try:
            payload = await _read_json(request)
        except ValueError:
            return JSONResponse({"detail": MESSAGES["invalid_payload"]}, status_code=400)

        try:
            token = validate_github_token_format(payload.get("token"))
        except TokenFormatError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)

        if not kr.is_available():
            return JSONResponse({"detail": MESSAGES["keyring_unavailable"]}, status_code=503)

        try:
            verif = await verify_github_token(token, cfg)
        except InvalidGitHubTokenError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        except GitHubNetworkError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=503)

        try:
            kr.set_password(KEYRING_SERVICE, KEYRING_USERNAME, token)
        except KeyringUnavailableError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=503)

        env_status = inspect_env_status(
            cfg,
            dotenv_path=dotenv_path,
            workspace=store,
            keyring_backend=kr,
        )
        shadowed = env_status["github_token_source"] in ("env", "dotenv")
        message = (
            MESSAGES["token_saved_shadowed"].format(
                source_label=env_status["github_token_source_label"]
            )
            if shadowed
            else MESSAGES["token_saved"]
        )
        return JSONResponse(
            {
                "saved": True,
                "shadowed": shadowed,
                "message": message,
                "rate_remaining": verif.rate_remaining,
                "rate_limit": verif.rate_limit,
                "env": env_status,
            }
        )

    async def test_github_credential(_request: Request) -> JSONResponse:
        resolved = resolve_credentials(
            workspace=store,
            dotenv_path=dotenv_path,
            keyring_backend=kr,
        )
        if not resolved.github_token:
            return JSONResponse({"detail": MESSAGES["token_missing"]}, status_code=400)

        try:
            verif = await verify_github_token(resolved.github_token, cfg)
        except InvalidGitHubTokenError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        except GitHubNetworkError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=503)

        env_status = inspect_env_status(
            cfg,
            dotenv_path=dotenv_path,
            workspace=store,
            keyring_backend=kr,
        )
        return JSONResponse(
            {
                "ok": True,
                "message": MESSAGES["token_test_ok"],
                "rate_remaining": verif.rate_remaining,
                "rate_limit": verif.rate_limit,
                "env": env_status,
            }
        )

    async def delete_github_credential(_request: Request) -> JSONResponse:
        deleted = kr.delete_password(KEYRING_SERVICE, KEYRING_USERNAME)
        env_status = inspect_env_status(
            cfg,
            dotenv_path=dotenv_path,
            workspace=store,
            keyring_backend=kr,
        )
        message = (
            MESSAGES["token_deleted_still_active"].format(
                source_label=env_status["github_token_source_label"]
            )
            if env_status["has_github_token"]
            else MESSAGES["token_deleted"]
        )
        return JSONResponse(
            {
                "deleted": deleted,
                "message": message,
                "env": env_status,
            }
        )

    async def post_scan(request: Request) -> JSONResponse:
        try:
            payload = await _read_json(request)
            scan_url = validate_scan_url_strict(payload.get("url"))
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=422)

        use_defender = bool(payload.get("use_defender", False))
        use_guarddog = bool(payload.get("use_guarddog", False))
        try:
            job = await jobs.start_scan(
                scan_url,
                use_defender=use_defender,
                use_guarddog=use_guarddog,
            )
        except AuditConflictError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=409)
        return JSONResponse(job.snapshot(include_result=False), status_code=202)

    async def post_scan_export(request: Request) -> JSONResponse:
        try:
            payload = await _read_json(request)
        except ValueError:
            return JSONResponse({"detail": MESSAGES["invalid_payload"]}, status_code=422)

        fmt = str(payload.get("format") or "human").strip().lower()
        if fmt not in ("human", "json"):
            return JSONResponse(
                {"detail": MESSAGES["scan_export_bad_format"]}, status_code=422
            )

        job_id = str(payload.get("job_id") or "").strip()
        history_id = str(payload.get("history_id") or "").strip()
        report_obj: ScanReport | None = None

        if job_id:
            try:
                job = jobs.get_job(job_id)
                if job.kind == "scan" and job.raw_scan_report is not None:
                    report_obj = job.raw_scan_report
            except AuditNotFoundError:
                report_obj = None
        if report_obj is None and history_id:
            entry = store.get_history_entry(history_id)
            if entry is not None and entry.get("kind") == "scan" and "report" in entry:
                report_obj = ScanReport.model_validate(entry["report"])

        if report_obj is None:
            return JSONResponse(
                {"detail": MESSAGES["scan_export_not_found"]}, status_code=404
            )

        content = (
            format_scan_json(report_obj)
            if fmt == "json"
            else format_scan_human(report_obj)
        )
        return JSONResponse(
            {
                "format": fmt,
                "content": content,
                "filename": f"copyrepo-scan-{report_obj.target.owner}-{report_obj.target.repo}.{'json' if fmt == 'json' else 'md'}",
            }
        )

    routes = [
        Route("/api/meta", get_meta, methods=["GET"]),
        Route("/api/audits", post_audit, methods=["POST"]),
        Route("/api/audits/{job_id}", get_audit, methods=["GET"]),
        Route("/api/audits/{job_id}/events", stream_audit_events, methods=["GET"]),
        Route("/api/audits/{job_id}/cancel", cancel_audit, methods=["POST"]),
        Route("/api/scans", post_scan, methods=["POST"]),
        Route("/api/scans/export", post_scan_export, methods=["POST"]),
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
        Route("/api/credentials/github", post_github_credential, methods=["POST"]),
        Route("/api/credentials/github/test", test_github_credential, methods=["POST"]),
        Route("/api/credentials/github", delete_github_credential, methods=["DELETE"]),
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
