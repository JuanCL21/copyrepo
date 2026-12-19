"""Step 5/5 contract guards: zero external CDNs, zero secret leakage, and intact owner/repo slugs."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
import respx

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
from copyrepo_ui.core_adapter import enrich_result_for_ui
from copyrepo_ui.workspace import WorkspaceStore

STATIC_DIR = Path(__file__).resolve().parents[1] / "src" / "copyrepo_ui" / "static"

_FORBIDDEN_CDN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"fonts\.googleapis\.com", re.IGNORECASE),
    re.compile(r"fonts\.gstatic\.com", re.IGNORECASE),
    re.compile(r"cdn\.jsdelivr\.net", re.IGNORECASE),
    re.compile(r"unpkg\.com", re.IGNORECASE),
    re.compile(r"cdnjs\.cloudflare\.com", re.IGNORECASE),
    re.compile(r"esm\.sh", re.IGNORECASE),
    re.compile(r"@import\s+url\(\s*['\"]?https?://", re.IGNORECASE),
    re.compile(r"url\(\s*['\"]?https?://", re.IGNORECASE),
    re.compile(r"<script[^>]+src=['\"]https?://", re.IGNORECASE),
    re.compile(r"<link[^>]+href=['\"]https?://", re.IGNORECASE),
)


def test_static_bundle_has_zero_external_cdns_or_google_fonts() -> None:
    checked_files = [
        p
        for p in STATIC_DIR.rglob("*")
        if p.is_file() and p.suffix.lower() in {".html", ".css", ".js"}
    ]
    assert len(checked_files) >= 5

    for path in checked_files:
        content = path.read_text(encoding="utf-8")
        for pat in _FORBIDDEN_CDN_PATTERNS:
            assert not pat.search(content), (
                f"Forbidden external URL pattern {pat.pattern!r} found in {path.name}"
            )


@respx.mock
async def test_api_never_leaks_secret_values_and_doctor_exposes_boolean_and_quota(
    tmp_path: Path,
) -> None:
    secret_gh = "ghp_LIVE_CONFIDENTIAL_SECRET_1234567890"
    secret_mail = "secops-private@corp.example"

    dotenv_path = tmp_path / ".env"
    dotenv_path.write_text(
        f"GITHUB_TOKEN={secret_gh}\nECOSYSTEMS_MAILTO={secret_mail}\n",
        encoding="utf-8",
    )

    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(
            200, json={"resources": {"core": {"remaining": 4812, "limit": 5000}}}
        )
    )
    respx.get(url__startswith="https://api.deps.dev/v3/projects/").mock(
        return_value=httpx.Response(200, json={"scorecard": {"overallScore": 8.0}})
    )
    respx.get("https://packages.ecosyste.ms/api/v1/packages/lookup").mock(
        return_value=httpx.Response(200, json=[])
    )

    settings_with_token = Settings(
        github_token=secret_gh,
        ecosystems_mailto=secret_mail,
        cache_path=tmp_path / "cache.db",
    )
    app_with_token = create_app(
        settings=settings_with_token,
        workspace=WorkspaceStore(tmp_path / "ws1.json"),
        dotenv_path=dotenv_path,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_with_token),
        base_url="http://127.0.0.1:8765",
    ) as client:
        for endpoint in ("/api/meta", "/api/doctor"):
            resp = await client.get(endpoint)
            assert resp.status_code == 200
            raw_text = resp.text
            assert secret_gh not in raw_text
            assert secret_mail not in raw_text
            assert "ghp_LIVE" not in raw_text

        doc_data = (await client.get("/api/doctor")).json()
        assert doc_data["env"]["has_github_token"] is True
        gh_entry = next(a for a in doc_data["apis"] if a["name"] == "github")
        assert gh_entry["rate_remaining"] == 4812
        assert gh_entry["rate_limit"] == 5000

    # Without token: has_github_token is False so the UI knows to render the 5,000/h hint
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(
            200, json={"resources": {"core": {"remaining": 44, "limit": 60}}}
        )
    )
    app_no_token = create_app(
        settings=Settings(github_token=None, cache_path=tmp_path / "cache2.db"),
        workspace=WorkspaceStore(tmp_path / "ws2.json"),
        dotenv_path=tmp_path / "missing.env",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_no_token),
        base_url="http://127.0.0.1:8765",
    ) as client:
        doc_unauth = (await client.get("/api/doctor")).json()
        assert doc_unauth["env"]["has_github_token"] is False
        gh_unauth = next(a for a in doc_unauth["apis"] if a["name"] == "github")
        assert gh_unauth["rate_remaining"] == 44
        assert gh_unauth["rate_limit"] == 60

    # Verify static drawer JS conditionally gates #github-token-hint on !env.has_github_token
    views_js = (STATIC_DIR / "views.js").read_text(encoding="utf-8")
    assert "if (!env.has_github_token)" in views_js
    assert "github-token-hint" in views_js


def test_repo_slugs_are_never_truncated_in_css_js_or_adapter() -> None:
    css = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
    slug_block_match = re.search(r"\.repo-slug-link\s*\{([^}]*)\}", css, re.S)
    assert slug_block_match is not None
    slug_css = slug_block_match.group(1).lower()
    assert "ellipsis" not in slug_css
    assert "nowrap" not in slug_css
    assert "overflow-wrap: anywhere" in slug_css

    for js_name in ("app.js", "views.js", "assay.js"):
        js_code = (STATIC_DIR / js_name).read_text(encoding="utf-8")
        assert "full_name.slice" not in js_code
        assert "full_name.substring" not in js_code

    long_slug = "organization-with-very-long-identifier/repository-name-for-hardware-usb-hid-firmware-controller"
    now = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
    req = AuditRequest(
        targets=[CapabilityTarget(name="usb_hid_firmware", queries=["usb hid"])],
        stack="python",
    )
    res = AuditResult(
        request=req,
        results=[
            TargetAuditResult(
                target_name="usb_hid_firmware",
                queries_used=["usb hid"],
                candidates_evaluated=1,
                top_repos=[
                    ScoredRepo(
                        target_name="usb_hid_firmware",
                        repo=RepoCandidate(
                            full_name=long_slug,
                            html_url=f"https://github.com/{long_slug}",
                            stars=250,
                            pushed_at=now,
                            license_spdx="MIT",
                        ),
                        security=SecurityMetrics(),
                        package=PackageMetrics(),
                        integration_mode="Package",
                        effective_license="MIT",
                        score=ScoreBreakdown(
                            maintenance=30.0,
                            adoption=15.0,
                            integration_fit=18.0,
                            legal_security=12.0,
                            total=75.0,
                        ),
                    )
                ],
            )
        ],
    )
    enriched = enrich_result_for_ui(res)
    assert enriched["audit"]["results"][0]["top_repos"][0]["repo"]["full_name"] == long_slug
    assert f"|{long_slug}|" in enriched["exports"]["compact"]
    assert f"|{long_slug}|" in enriched["exports"]["prompt"]
