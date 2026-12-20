"""Tests for Security Review UI API, strict URL validation, SSE/cancel, exports, and XSS safety."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from copyrepo.config import Settings
from copyrepo.models import AuditRequest, AuditResult, CapabilityTarget, TargetAuditResult
from copyrepo.security import (
    BinaryArtifact,
    EngineStatus,
    ResolvedTarget,
    ScanFinding,
    ScanReport,
)
from copyrepo_ui.app import create_app
from copyrepo_ui.core_adapter import validate_scan_url_strict
from copyrepo_ui.jobs import AuditJobManager
from copyrepo_ui.workspace import MAX_HISTORY_ENTRIES, WorkspaceStore

ORIGIN = "http://127.0.0.1:8765"
BASE_URL = "http://127.0.0.1:8765"
XSS_EXCERPT = "<script>alert(1)</script><img src=x onerror=alert(2)>"


def _sample_scan_report(url: str = "https://github.com/acme/demo-skill") -> ScanReport:
    sha = "d" * 40
    return ScanReport(
        target=ResolvedTarget(
            original_url=url,
            source_kind="github_repo",
            owner="acme",
            repo="demo-skill",
            commit_sha=sha,
        ),
        risk_score=30,
        verdict="Revisar",
        files_scanned=18,
        findings=[
            ScanFinding(
                id="EXEC-CURL-PIPE",
                severity="medium",
                category="download_exec",
                file="scripts/install.sh",
                line=12,
                message="Descarga y ejecución en script de instalación.",
                excerpt=XSS_EXCERPT,
            ),
            ScanFinding(
                id="OBFUSC-BLOB",
                severity="medium",
                category="obfuscation",
                file="src/loader.py",
                line=4,
                message="Blob Base64 largo detectado.",
                excerpt="QUFBQUFB…",
            ),
        ],
        hygiene_findings=[
            ScanFinding(
                id="GHA-SECRET-EXPR",
                severity="medium",
                category="github_actions",
                file=".github/workflows/ci.yml",
                line=22,
                message="Secreto interpolado en comando run:.",
                excerpt="echo ${{ secrets.TOKEN }}",
            ),
            ScanFinding(
                id="BINARY-ARTIFACT",
                severity="low",
                category="binary",
                file="bin/helper.exe",
                line=1,
                message="Archivo binario incluido (.exe, 4096 bytes).",
                excerpt="abcdef0123456789…",
            ),
        ],
        binaries=[
            BinaryArtifact(
                file="bin/helper.exe",
                size_bytes=4096,
                sha256="ab" * 32,
                virustotal_url=f"https://www.virustotal.com/gui/file/{'ab' * 32}",
            )
        ],
        engines=[
            EngineStatus(name="copyrepo-static", status="ran", detail="18 archivo(s)."),
            EngineStatus(name="yara", status="skipped", detail="No instalado."),
            EngineStatus(name="defender", status="skipped", detail="Desactivado."),
            EngineStatus(name="guarddog", status="skipped", detail="Desactivado."),
        ],
    )


async def _fast_scan_runner(
    url: str, _settings: Settings, _def: bool, _gd: bool
) -> ScanReport:
    await asyncio.sleep(0.01)
    return _sample_scan_report(url)


def test_validate_scan_url_strict_accepts_only_https_github_and_skills_sh() -> None:
    assert validate_scan_url_strict("https://github.com/pallets/flask") == "https://github.com/pallets/flask"
    assert validate_scan_url_strict("https://www.github.com/pallets/flask") == "https://www.github.com/pallets/flask"
    assert validate_scan_url_strict("https://skills.sh/acme/skills/pdf") == "https://skills.sh/acme/skills/pdf"
    assert validate_scan_url_strict("https://www.skills.sh/acme/skills/pdf") == "https://www.skills.sh/acme/skills/pdf"


async def test_scan_api_403_422_409_cancel_export_and_history(tmp_path: Path) -> None:
    started_ev = asyncio.Event()
    cancelled_ev = asyncio.Event()

    async def _slow_scan_runner(
        url: str, _settings: Settings, _def: bool, _gd: bool
    ) -> ScanReport:
        started_ev.set()
        try:
            await asyncio.sleep(10.0)
            return _sample_scan_report(url)
        except asyncio.CancelledError:
            cancelled_ev.set()
            raise

    store = WorkspaceStore(tmp_path / "ui_workspace.json")
    cfg = Settings(cache_path=tmp_path / "cache.db")
    jobs = AuditJobManager(
        settings=cfg,
        workspace=store,
        scan_runner=_slow_scan_runner,
        heartbeat_seconds=0.05,
    )
    app = create_app(settings=cfg, workspace=store, job_manager=jobs)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        # 1. 403 without Origin
        assert (
            await client.post("/api/scans", json={"url": "https://github.com/acme/demo"})
        ).status_code == 403
        assert (
            await client.post("/api/scans/export", json={"format": "human"})
        ).status_code == 403

        # 2. 422 on disallowed URLs (127.0.0.1, file://, http://github.com, lookalike domain, port)
        bad_urls = (
            "http://127.0.0.1:8765/api/meta",
            "https://127.0.0.1/owner/repo",
            "file:///etc/passwd",
            "http://github.com/pallets/flask",
            "https://github.com.evil.example/pallets/flask",
            "https://github.com:8443/pallets/flask",
            "https://evil.example.com/a/b",
            "",
        )
        for bad in bad_urls:
            r_bad = await client.post(
                "/api/scans", json={"url": bad}, headers={"Origin": ORIGIN}
            )
            assert r_bad.status_code == 422, f"Expected 422 for {bad!r}, got {r_bad.status_code}"

        # 3. 202 start + 409 conflict (both scan and audit share single-flight lock) + cancel
        r_start = await client.post(
            "/api/scans",
            json={"url": "https://github.com/acme/demo-skill"},
            headers={"Origin": ORIGIN},
        )
        assert r_start.status_code == 202
        job_id = r_start.json()["job_id"]
        await asyncio.wait_for(started_ev.wait(), timeout=2.0)

        r_conflict_scan = await client.post(
            "/api/scans",
            json={"url": "https://github.com/acme/other"},
            headers={"Origin": ORIGIN},
        )
        assert r_conflict_scan.status_code == 409

        r_conflict_audit = await client.post(
            "/api/audits",
            json={"targets": [{"name": "hid", "queries": ["hidapi"]}]},
            headers={"Origin": ORIGIN},
        )
        assert r_conflict_audit.status_code == 409

        r_cancel = await client.post(
            f"/api/audits/{job_id}/cancel", headers={"Origin": ORIGIN}
        )
        assert r_cancel.status_code == 200
        assert r_cancel.json()["status"] == "cancelled"
        assert cancelled_ev.is_set() is True

    # 4. Full completed scan flow + SSE + history + server-side export
    fast_jobs = AuditJobManager(
        settings=cfg,
        workspace=store,
        scan_runner=_fast_scan_runner,
        heartbeat_seconds=0.05,
    )
    app2 = create_app(settings=cfg, workspace=store, job_manager=fast_jobs)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2), base_url=BASE_URL
    ) as client:
        r_ok = await client.post(
            "/api/scans",
            json={"url": "https://github.com/acme/demo-skill"},
            headers={"Origin": ORIGIN},
        )
        assert r_ok.status_code == 202
        scan_job_id = r_ok.json()["job_id"]

        events: list[tuple[str, dict[str, object]]] = []
        async with client.stream("GET", f"/api/audits/{scan_job_id}/events") as stream:
            assert stream.status_code == 200
            ev_name = "message"
            async for raw in stream.aiter_lines():
                line = raw.strip()
                if line.startswith("event:"):
                    ev_name = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    events.append((ev_name, json.loads(line.split(":", 1)[1].strip())))

        completed = next(d for ev, d in events if ev == "completed")
        hist_id = completed["history_id"]
        assert hist_id

        # History records kind="scan" alongside audits
        r_hist = await client.get("/api/history")
        assert r_hist.status_code == 200
        h_item = r_hist.json()["items"][0]
        assert h_item["kind"] == "scan"
        assert h_item["verdict"] == "Revisar"

        # Server-side export by job_id and history_id (does NOT trust browser-supplied report)
        r_exp_h = await client.post(
            "/api/scans/export",
            json={"job_id": scan_job_id, "format": "human"},
            headers={"Origin": ORIGIN},
        )
        assert r_exp_h.status_code == 200
        assert "acme/demo-skill" in r_exp_h.json()["content"]
        assert "Higiene de seguridad" in r_exp_h.json()["content"]

        r_exp_j = await client.post(
            "/api/scans/export",
            json={"history_id": hist_id, "format": "json"},
            headers={"Origin": ORIGIN},
        )
        assert r_exp_j.status_code == 200
        parsed_json = json.loads(r_exp_j.json()["content"])
        assert parsed_json["verdict"] == "Revisar"

        # Reject invalid format and nonexistent id
        assert (
            await client.post(
                "/api/scans/export",
                json={"history_id": hist_id, "format": "xml"},
                headers={"Origin": ORIGIN},
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/scans/export",
                json={"history_id": "does-not-exist", "format": "human"},
                headers={"Origin": ORIGIN},
            )
        ).status_code == 404


def test_history_caps_mixed_audits_and_scans_at_50(tmp_path: Path) -> None:
    store = WorkspaceStore(tmp_path / "ui_workspace.json")
    dummy_audit = AuditResult(
        request=AuditRequest(targets=[CapabilityTarget(name="t", queries=["q"])]),
        results=[TargetAuditResult(target_name="t", queries_used=["q"])],
    )
    for _ in range(30):
        store.record_audit(dummy_audit)
    for i in range(30):
        store.record_scan(_sample_scan_report(f"https://github.com/acme/repo-{i}"))

    items = store.list_history()
    assert len(items) == MAX_HISTORY_ENTRIES == 50
    assert items[0]["kind"] == "scan"
    assert items[-1]["kind"] == "audit"


def test_security_view_uses_textcontent_never_innerhtml_for_excerpts() -> None:
    views_js = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "copyrepo_ui"
        / "static"
        / "views.js"
    ).read_text(encoding="utf-8")
    sec_slice = views_js.split("export function renderSecurityView", 1)[1]
    # Only clearing container.innerHTML = "" is allowed; never assign finding data to innerHTML
    inner_hits = [ln.strip() for ln in sec_slice.splitlines() if "innerHTML" in ln]
    assert all(ln == 'container.innerHTML = "";' for ln in inner_hits)
    assert "pre.textContent = finding.excerpt" in views_js
    assert "msgEl.textContent = finding.message" in views_js
