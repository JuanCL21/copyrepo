"""Step 2/5 tests: ASGI loopback Host/Origin guard (403), single-flight (409), SSE + cancel, and CLI."""

from __future__ import annotations

import asyncio
import json
import socket
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from copyrepo.config import Settings
from copyrepo.models import (
    AuditRequest,
    AuditResult,
    CapabilityTarget,
    PackageMetrics,
    RepoCandidate,
    ScoreBreakdown,
    ScoredRepo,
    SecurityMetrics,
    TargetAuditResult,
)
from copyrepo_ui.app import create_app
from copyrepo_ui.cli import main as cli_main
from copyrepo_ui.jobs import AuditJobManager
from copyrepo_ui.workspace import WorkspaceStore

NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=timezone.utc)
ORIGIN = "http://127.0.0.1:8765"
BASE_URL = "http://127.0.0.1:8765"


def _build_fake_result(request: AuditRequest, slug: str = "trezor/cython-hidapi") -> AuditResult:
    scored = ScoredRepo(
        target_name=request.targets[0].name,
        repo=RepoCandidate(
            full_name=slug,
            html_url=f"https://github.com/{slug}",
            description="USB HID device bindings",
            language="Python",
            stars=540,
            forks=130,
            pushed_at=NOW,
            license_spdx="MIT",
        ),
        security=SecurityMetrics(scorecard_score=7.0, osv_total_count=0),
        package=PackageMetrics(
            ecosystem="pypi",
            package_name="hidapi",
            downloads_monthly=390_000,
            dependent_repos_count=290,
        ),
        integration_mode="Package",
        effective_license="MIT",
        score=ScoreBreakdown(
            maintenance=31.0,
            adoption=21.0,
            integration_fit=18.0,
            legal_security=13.2,
            total=83.2,
        ),
        flags=[],
    )
    return AuditResult(
        request=request,
        results=[
            TargetAuditResult(
                target_name=request.targets[0].name,
                queries_used=list(request.targets[0].queries),
                candidates_evaluated=12,
                top_repos=[scored],
            )
        ],
        markdown=f"|Target|Repo|\n|---|---|\n|{request.targets[0].name}|{slug}|",
    )


async def _fast_runner(request: AuditRequest, _settings: Settings) -> AuditResult:
    await asyncio.sleep(0.01)
    return _build_fake_result(request)


async def test_host_and_origin_loopback_security_and_zero_cors(tmp_path: Path) -> None:
    settings = Settings(cache_path=tmp_path / "cache.db")
    store = WorkspaceStore(tmp_path / "ui_workspace.json")
    app = create_app(settings=settings, workspace=store, audit_runner=_fast_runner)
    transport = httpx.ASGITransport(app=app)

    # 1. Valid loopback Host variants (127.0.0.1, localhost, [::1], with and without port)
    valid_hosts = (
        ("http://127.0.0.1", "http://127.0.0.1"),
        ("http://127.0.0.1:8765", "http://127.0.0.1:8765"),
        ("http://localhost", "http://localhost"),
        ("http://localhost:8765", "http://localhost:8765"),
        ("http://[::1]", "http://[::1]"),
        ("http://[::1]:8765", "http://[::1]:8765"),
    )
    for base, orig in valid_hosts:
        async with httpx.AsyncClient(transport=transport, base_url=base) as client:
            r_get = await client.get("/api/meta")
            assert r_get.status_code == 200, f"Expected 200 for Host={base}"
            # Must NEVER attach CORS headers
            assert not any(
                k.lower().startswith("access-control-") for k in r_get.headers.keys()
            )

            r_post = await client.post("/api/cache/purge", headers={"Origin": orig})
            assert r_post.status_code == 200, f"Expected 200 for Origin={orig}"

    # 2. Invalid Host rejected with 403 on ALL routes (GET, POST, SSE)
    bad_hosts = (
        "evil.example.com",
        "0.0.0.0:8765",
        "192.168.1.25:8765",
        "127.0.0.1.evil.com",
        "[::2]:8765",
    )
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        for bad_host in bad_hosts:
            for method, path in (
                ("GET", "/api/meta"),
                ("GET", "/api/audits/nonexistent/events"),
                ("POST", "/api/audits"),
                ("POST", "/api/cache/purge"),
            ):
                resp = await client.request(
                    method,
                    path,
                    headers={"Host": bad_host, "Origin": f"http://{bad_host}"},
                )
                assert resp.status_code == 403, f"Host {bad_host} on {method} {path} must 403"

    # 3. Missing or mismatched Origin rejected with 403 on ALL mutating endpoints
    mutating_calls = (
        ("POST", "/api/audits", {"targets": [{"name": "hid", "queries": ["hidapi"]}]}),
        ("POST", "/api/audits/abc123/cancel", {}),
        ("POST", "/api/cache/purge", {}),
        ("PUT", "/api/defaults", {"stack": "rust"}),
        ("POST", "/api/shortlist", {}),
        ("DELETE", "/api/history/abc123", None),
    )
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        for method, path, body in mutating_calls:
            # Missing Origin -> 403
            r_no_orig = await client.request(method, path, json=body)
            assert r_no_orig.status_code == 403

            # Foreign Origin -> 403
            r_evil = await client.request(
                method, path, json=body, headers={"Origin": "http://evil.com"}
            )
            assert r_evil.status_code == 403

            # Different port Origin -> 403
            r_wrong_port = await client.request(
                method, path, json=body, headers={"Origin": "http://127.0.0.1:9999"}
            )
            assert r_wrong_port.status_code == 403


async def test_single_flight_409_and_real_cancellation(tmp_path: Path) -> None:
    started_ev = asyncio.Event()
    cancelled_ev = asyncio.Event()

    async def _slow_runner(request: AuditRequest, _settings: Settings) -> AuditResult:
        started_ev.set()
        try:
            await asyncio.sleep(10.0)
            return _build_fake_result(request)
        except asyncio.CancelledError:
            cancelled_ev.set()
            raise

    settings = Settings(cache_path=tmp_path / "cache.db")
    store = WorkspaceStore(tmp_path / "ui_workspace.json")
    jobs = AuditJobManager(
        settings=settings,
        workspace=store,
        audit_runner=_slow_runner,
        heartbeat_seconds=0.05,
    )
    app = create_app(settings=settings, workspace=store, job_manager=jobs)
    transport = httpx.ASGITransport(app=app)

    payload = {
        "targets": [{"name": "usb_hid", "queries": ["usb hid mouse"]}],
        "stack": "python",
    }

    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        r1 = await client.post("/api/audits", json=payload, headers={"Origin": ORIGIN})
        assert r1.status_code == 202
        job_id = r1.json()["job_id"]

        await asyncio.wait_for(started_ev.wait(), timeout=2.0)

        # Second concurrent audit must be rejected with 409 Conflict
        r2 = await client.post("/api/audits", json=payload, headers={"Origin": ORIGIN})
        assert r2.status_code == 409
        assert "auditoría en curso" in r2.json()["detail"]

        # Cancel active audit
        rc = await client.post(
            f"/api/audits/{job_id}/cancel", headers={"Origin": ORIGIN}
        )
        assert rc.status_code == 200
        assert rc.json()["status"] == "cancelled"
        assert cancelled_ev.is_set() is True

        # Slot is now free for a subsequent audit
        assert jobs.active_job is None


async def test_sse_stream_history_shortlist_and_exports_flow(tmp_path: Path) -> None:
    settings = Settings(cache_path=tmp_path / "cache.db")
    store = WorkspaceStore(tmp_path / "ui_workspace.json")
    jobs = AuditJobManager(
        settings=settings,
        workspace=store,
        audit_runner=_fast_runner,
        heartbeat_seconds=0.05,
    )
    app = create_app(settings=settings, workspace=store, job_manager=jobs)
    transport = httpx.ASGITransport(app=app)

    payload = {
        "targets": [{"name": "usb_hid", "queries": ["hidapi"]}],
        "stack": "python",
    }

    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        r_start = await client.post(
            "/api/audits", json=payload, headers={"Origin": ORIGIN}
        )
        assert r_start.status_code == 202
        job_id = r_start.json()["job_id"]

        # Consume SSE stream to completion
        events: list[tuple[str, dict[str, object]]] = []
        async with client.stream("GET", f"/api/audits/{job_id}/events") as stream:
            assert stream.status_code == 200
            current_event = "message"
            async for raw_line in stream.aiter_lines():
                line = raw_line.strip()
                if line.startswith("event:"):
                    current_event = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    data_str = line.split(":", 1)[1].strip()
                    events.append((current_event, json.loads(data_str)))

        event_names = [e[0] for e in events]
        assert "completed" in event_names
        completed_payload = next(d for ev, d in events if ev == "completed")
        scored_repo = completed_payload["data"]["audit"]["results"][0]["top_repos"][0]  # type: ignore[index]
        assert scored_repo["repo"]["full_name"] == "trezor/cython-hidapi"

        # History automatically recorded
        r_hist = await client.get("/api/history")
        assert r_hist.status_code == 200
        hist_items = r_hist.json()["items"]
        assert len(hist_items) == 1
        entry_id = hist_items[0]["id"]

        r_hist_detail = await client.get(f"/api/history/{entry_id}")
        assert r_hist_detail.status_code == 200
        assert "trezor/cython-hidapi" in r_hist_detail.json()["data"]["exports"]["compact"]

        # Official formatter export endpoint
        r_exp = await client.post(
            "/api/export",
            json={"audit": completed_payload["data"]["audit"]},  # type: ignore[index]
            headers={"Origin": ORIGIN},
        )
        assert r_exp.status_code == 200
        assert r_exp.json()["compact_chars"] <= 1800

        # Shortlist save and delete
        r_sl = await client.post(
            "/api/shortlist",
            json={"scored_repo": scored_repo, "note": "Candidato principal HID"},
            headers={"Origin": ORIGIN},
        )
        assert r_sl.status_code == 200
        assert (await client.get("/api/shortlist")).json()["items"][0]["note"] == "Candidato principal HID"

        r_del_sl = await client.delete(
            "/api/shortlist",
            params={"repo": "trezor/cython-hidapi"},
            headers={"Origin": ORIGIN},
        )
        assert r_del_sl.status_code == 200
        assert (await client.get("/api/shortlist")).json()["items"] == []


async def test_cli_occupied_port_message_and_shutdown_cancels_active_audit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Occupied port on 127.0.0.1 exits with code 1 and suggests --port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen(1)
        busy_port = occupied.getsockname()[1]

        rc = cli_main(["--port", str(busy_port), "--no-open"])
        captured = capsys.readouterr()
        assert rc == 1
        assert "--port" in captured.err
        assert str(busy_port) in captured.err

    # 2. Shutdown (triggered on Ctrl+C / lifespan exit) cancels active audit cleanly
    cancelled = asyncio.Event()

    async def _hanging_runner(_req: AuditRequest, _cfg: Settings) -> AuditResult:
        try:
            await asyncio.sleep(30.0)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        raise AssertionError("unreachable")

    jobs = AuditJobManager(
        settings=Settings(cache_path=tmp_path / "cache.db"),
        workspace=WorkspaceStore(tmp_path / "ui_workspace.json"),
        audit_runner=_hanging_runner,
    )
    job = await jobs.start_audit(
        AuditRequest(targets=[CapabilityTarget(name="hid", queries=["hidapi"])])
    )
    await asyncio.sleep(0.02)
    await jobs.shutdown()
    assert cancelled.is_set() is True
    assert job.status == "cancelled"


async def test_static_workbench_shell_and_assets_served_on_loopback(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(cache_path=tmp_path / "cache.db"),
        workspace=WorkspaceStore(tmp_path / "ui_workspace.json"),
        audit_runner=_fast_runner,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        r_html = await client.get("/")
        assert r_html.status_code == 200
        assert "CopyRepo" in r_html.text
        assert "/styles.css" in r_html.text
        assert "/app.js" in r_html.text

        r_css = await client.get("/styles.css")
        assert r_css.status_code == 200
        assert "/fonts/IBMPlexSans-Regular.woff2" in r_css.text

        r_js = await client.get("/app.js")
        assert r_js.status_code == 200
        assert "createAssayBarDOM" in r_js.text

        r_strings = await client.get("/strings.es.js")
        assert r_strings.status_code == 200
        assert "Control USB HID" in r_strings.text

        r_assay = await client.get("/assay.js")
        assert r_assay.status_code == 200
        assert "computeAssayGeometry" in r_assay.text

        r_views = await client.get("/views.js")
        assert r_views.status_code == 200
        assert "renderCompareView" in r_views.text
        assert "createCommandPaletteController" in r_views.text
