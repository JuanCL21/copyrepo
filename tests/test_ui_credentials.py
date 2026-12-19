"""Step 2/3 tests: write-only GitHub credentials, keyring priority, validation, and zero secret leaks."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import respx

from copyrepo.config import Settings
from copyrepo.models import (
    AuditRequest,
    AuditResult,
    CapabilityTarget,
    TargetAuditResult,
)
from copyrepo_ui.app import create_app
from copyrepo_ui.credentials import (
    GitHubNetworkError,
    InvalidGitHubTokenError,
    KEYRING_SERVICE,
    KEYRING_USERNAME,
    MemoryKeyringBackend,
    TokenFormatError,
    build_effective_settings,
    resolve_credentials,
    validate_github_token_format,
    verify_github_token,
)
from copyrepo_ui.workspace import WorkspaceStore

ORIGIN = "http://127.0.0.1:8765"
BASE_URL = "http://127.0.0.1:8765"
FAKE_TOKEN = "ghp_TEST_ONLY_FICTITIOUS_TOKEN_9876543210"
FAKE_TOKEN_ENV = "ghp_ENV_OVERRIDE_FICTITIOUS_TOKEN_1111"
FAKE_TOKEN_DOTENV = "ghp_DOTENV_FICTITIOUS_TOKEN_2222"


# ── Module-level unit tests ───────────────────────────────────────────────────


def test_validate_github_token_format_and_no_echo_in_errors() -> None:
    assert validate_github_token_format(FAKE_TOKEN) == FAKE_TOKEN

    bad_inputs = [
        "",
        None,
        12345,
        "ghp_has space_token",
        "ghp_leading ",
        " ghp_trailing",
        "ghp_newline\ntoken",
        "ghp_tab\ttoken",
        "ghp_ctrl\x00token",
        "ghp_del\x7ftoken",
        "ghp_nonascii_ñ_token",
    ]
    for bad in bad_inputs:
        with pytest.raises(TokenFormatError) as exc_info:
            validate_github_token_format(bad)
        if isinstance(bad, str) and bad:
            assert bad not in str(exc_info.value)


def test_resolve_credentials_priority_and_unavailable_keyring(tmp_path: Path) -> None:
    dotenv_file = tmp_path / ".env"
    ws = WorkspaceStore(tmp_path / "ui_workspace.json")
    ws.update_defaults({"ecosystems_mailto": "ws@example.com"})
    kr = MemoryKeyringBackend(available=True)

    # 1. None configured -> none (mailto comes from workspace)
    r0 = resolve_credentials(
        workspace=ws, dotenv_path=dotenv_file, keyring_backend=kr, environ={}
    )
    assert r0.github_token is None
    assert r0.github_token_source == "none"
    assert r0.keyring_available is True
    assert r0.keyring_has_token is False
    assert r0.ecosystems_mailto == "ws@example.com"
    assert r0.ecosystems_mailto_source == "workspace"

    # 2. Keyring only
    kr.set_password(KEYRING_SERVICE, KEYRING_USERNAME, FAKE_TOKEN)
    r_kr = resolve_credentials(
        workspace=ws, dotenv_path=dotenv_file, keyring_backend=kr, environ={}
    )
    assert r_kr.github_token == FAKE_TOKEN
    assert r_kr.github_token_source == "keyring"
    assert r_kr.keyring_has_token is True

    # 3. .env beats keyring
    dotenv_file.write_text(
        f"GITHUB_TOKEN={FAKE_TOKEN_DOTENV}\nECOSYSTEMS_MAILTO=dotenv@example.com\n",
        encoding="utf-8",
    )
    r_dot = resolve_credentials(
        workspace=ws, dotenv_path=dotenv_file, keyring_backend=kr, environ={}
    )
    assert r_dot.github_token == FAKE_TOKEN_DOTENV
    assert r_dot.github_token_source == "dotenv"
    assert r_dot.ecosystems_mailto == "dotenv@example.com"
    assert r_dot.ecosystems_mailto_source == "dotenv"

    # 4. env beats .env and keyring
    r_env = resolve_credentials(
        workspace=ws,
        dotenv_path=dotenv_file,
        keyring_backend=kr,
        environ={
            "GITHUB_TOKEN": FAKE_TOKEN_ENV,
            "ECOSYSTEMS_MAILTO": "env@example.com",
        },
    )
    assert r_env.github_token == FAKE_TOKEN_ENV
    assert r_env.github_token_source == "env"
    assert r_env.ecosystems_mailto == "env@example.com"
    assert r_env.ecosystems_mailto_source == "env"

    # 5. Unavailable keyring degrades cleanly without crashing
    kr_down = MemoryKeyringBackend(available=False)
    r_down = resolve_credentials(
        workspace=ws, dotenv_path=tmp_path / "missing.env", keyring_backend=kr_down, environ={}
    )
    assert r_down.keyring_available is False
    assert r_down.keyring_has_token is False
    assert r_down.github_token is None
    assert r_down.github_token_source == "none"


@respx.mock
async def test_verify_github_token_status_semantics() -> None:
    cfg = Settings(http_timeout_seconds=2.0)

    # 200 with limit > 60 -> valid
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(
            200, json={"resources": {"core": {"remaining": 4950, "limit": 5000}}}
        )
    )
    res = await verify_github_token(FAKE_TOKEN, cfg)
    assert res.rate_remaining == 4950
    assert res.rate_limit == 5000

    # 200 with limit <= 60 (token not applied) -> InvalidGitHubTokenError (400)
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(
            200, json={"resources": {"core": {"remaining": 58, "limit": 60}}}
        )
    )
    with pytest.raises(InvalidGitHubTokenError):
        await verify_github_token(FAKE_TOKEN, cfg)

    # 401 -> InvalidGitHubTokenError
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(401, json={"message": "Bad credentials"})
    )
    with pytest.raises(InvalidGitHubTokenError):
        await verify_github_token(FAKE_TOKEN, cfg)

    # 403 with X-RateLimit-Remaining: 0 -> GitHubNetworkError (quota exhausted)
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(
            403,
            headers={"X-RateLimit-Remaining": "0"},
            json={"message": "API rate limit exceeded"},
        )
    )
    with pytest.raises(GitHubNetworkError, match="cuota agotado"):
        await verify_github_token(FAKE_TOKEN, cfg)

    # 403 without X-RateLimit-Remaining: 0 -> InvalidGitHubTokenError
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(403, json={"message": "Forbidden"})
    )
    with pytest.raises(InvalidGitHubTokenError):
        await verify_github_token(FAKE_TOKEN, cfg)

    # 429 -> GitHubNetworkError
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(429, json={"message": "Too many requests"})
    )
    with pytest.raises(GitHubNetworkError, match="No se pudo contactar a GitHub"):
        await verify_github_token(FAKE_TOKEN, cfg)

    # 502 -> GitHubNetworkError
    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(502, text="Bad Gateway")
    )
    with pytest.raises(GitHubNetworkError, match="No se pudo contactar a GitHub"):
        await verify_github_token(FAKE_TOKEN, cfg)

    # Timeout -> GitHubNetworkError
    respx.get("https://api.github.com/rate_limit").mock(
        side_effect=httpx.ReadTimeout("timed out")
    )
    with pytest.raises(GitHubNetworkError, match="No se pudo contactar a GitHub"):
        await verify_github_token(FAKE_TOKEN, cfg)


# ── API Endpoint & Security Tests ─────────────────────────────────────────────


@respx.mock
async def test_credentials_endpoints_security_403_400_503_and_zero_leak(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    kr = MemoryKeyringBackend(available=True)
    ws_path = tmp_path / "ui_workspace.json"
    ws = WorkspaceStore(ws_path)
    seen_audit_tokens: list[str | None] = []

    async def _capturing_runner(req: AuditRequest, eff_cfg: Settings) -> AuditResult:
        seen_audit_tokens.append(eff_cfg.github_token)
        return AuditResult(
            request=req,
            results=[
                TargetAuditResult(
                    target_name=req.targets[0].name,
                    queries_used=list(req.targets[0].queries),
                    candidates_evaluated=0,
                    top_repos=[],
                )
            ],
            markdown="|Target|Repo|\n|---|---|\n|t|(none)|",
        )

    app = create_app(
        settings=Settings(cache_path=tmp_path / "cache.db"),
        workspace=ws,
        audit_runner=_capturing_runner,
        dotenv_path=tmp_path / "missing.env",
        keyring_backend=kr,
    )
    transport = httpx.ASGITransport(app=app)
    all_responses: list[httpx.Response] = []

    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
        # 1. 403 without Origin on all 3 credential endpoints
        for method, path, body in (
            ("POST", "/api/credentials/github", {"token": FAKE_TOKEN}),
            ("POST", "/api/credentials/github/test", {}),
            ("DELETE", "/api/credentials/github", None),
        ):
            r = await client.request(method, path, json=body)
            all_responses.append(r)
            assert r.status_code == 403

        # 2. 400 on malformed tokens (never calls GitHub, never saves, never echoes)
        for bad_tok in ("ghp_with space", "ghp_ctrl\nline", "ghp_ñ_unicode"):
            r_bad = await client.post(
                "/api/credentials/github",
                json={"token": bad_tok},
                headers={"Origin": ORIGIN},
            )
            all_responses.append(r_bad)
            assert r_bad.status_code == 400
            assert bad_tok not in r_bad.text
            assert kr.get_password(KEYRING_SERVICE, KEYRING_USERNAME) is None

        # 3. 400 on invalid token (401 and 200 with limit=60) -> never saves
        respx.get("https://api.github.com/rate_limit").mock(
            return_value=httpx.Response(401)
        )
        r_401 = await client.post(
            "/api/credentials/github",
            json={"token": FAKE_TOKEN},
            headers={"Origin": ORIGIN},
        )
        all_responses.append(r_401)
        assert r_401.status_code == 400
        assert kr.get_password(KEYRING_SERVICE, KEYRING_USERNAME) is None

        respx.get("https://api.github.com/rate_limit").mock(
            return_value=httpx.Response(
                200, json={"resources": {"core": {"remaining": 55, "limit": 60}}}
            )
        )
        r_lim60 = await client.post(
            "/api/credentials/github",
            json={"token": FAKE_TOKEN},
            headers={"Origin": ORIGIN},
        )
        all_responses.append(r_lim60)
        assert r_lim60.status_code == 400
        assert kr.get_password(KEYRING_SERVICE, KEYRING_USERNAME) is None

        # 4. 503 on network timeout -> not reported as invalid token, never saves
        respx.get("https://api.github.com/rate_limit").mock(
            side_effect=httpx.ConnectTimeout("timeout")
        )
        r_503 = await client.post(
            "/api/credentials/github",
            json={"token": FAKE_TOKEN},
            headers={"Origin": ORIGIN},
        )
        all_responses.append(r_503)
        assert r_503.status_code == 503
        assert "No se pudo contactar a GitHub" in r_503.json()["detail"]
        assert kr.get_password(KEYRING_SERVICE, KEYRING_USERNAME) is None

        # 5. Valid save (200, limit=5000) -> saved in keyring, reflected in meta, test, and run_audit
        respx.get("https://api.github.com/rate_limit").mock(
            return_value=httpx.Response(
                200, json={"resources": {"core": {"remaining": 4992, "limit": 5000}}}
            )
        )
        r_save = await client.post(
            "/api/credentials/github",
            json={"token": FAKE_TOKEN},
            headers={"Origin": ORIGIN},
        )
        all_responses.append(r_save)
        assert r_save.status_code == 200
        save_data = r_save.json()
        assert save_data["saved"] is True
        assert save_data["shadowed"] is False
        assert save_data["rate_remaining"] == 4992
        assert save_data["rate_limit"] == 5000
        assert save_data["env"]["has_github_token"] is True
        assert save_data["env"]["github_token_source"] == "keyring"

        # Test endpoint uses stored keyring token
        r_test = await client.post(
            "/api/credentials/github/test", headers={"Origin": ORIGIN}
        )
        all_responses.append(r_test)
        assert r_test.status_code == 200
        assert r_test.json()["ok"] is True
        assert r_test.json()["rate_remaining"] == 4992

        # Audit runner dynamically receives the keyring token in effective Settings
        r_aud = await client.post(
            "/api/audits",
            json={"targets": [{"name": "hid", "queries": ["hidapi"]}]},
            headers={"Origin": ORIGIN},
        )
        all_responses.append(r_aud)
        assert r_aud.status_code == 202
        job_id = r_aud.json()["job_id"]
        for _ in range(40):
            r_poll = await client.get(f"/api/audits/{job_id}")
            all_responses.append(r_poll)
            if r_poll.json()["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert seen_audit_tokens == [FAKE_TOKEN]

        # Save ECOSYSTEMS_MAILTO in ui_workspace.json defaults
        r_def = await client.put(
            "/api/defaults",
            json={"ecosystems_mailto": "dev@example.org"},
            headers={"Origin": ORIGIN},
        )
        all_responses.append(r_def)
        assert r_def.status_code == 200
        assert r_def.json()["defaults"]["ecosystems_mailto"] == "dev@example.org"

        # Delete token from keyring
        r_del = await client.delete(
            "/api/credentials/github", headers={"Origin": ORIGIN}
        )
        all_responses.append(r_del)
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True
        assert r_del.json()["env"]["has_github_token"] is False
        assert r_del.json()["env"]["github_token_source"] == "none"

        # Test endpoint when no token is configured -> 400
        r_test_missing = await client.post(
            "/api/credentials/github/test", headers={"Origin": ORIGIN}
        )
        all_responses.append(r_test_missing)
        assert r_test_missing.status_code == 400

    # Zero-leak audit across ALL HTTP responses, headers, logs, ui_workspace.json, and .env.example
    for resp in all_responses:
        assert FAKE_TOKEN not in resp.text
        for h_val in resp.headers.values():
            assert FAKE_TOKEN not in h_val

    for record in caplog.records:
        assert FAKE_TOKEN not in record.getMessage()

    assert ws_path.is_file()
    ws_content = ws_path.read_text(encoding="utf-8")
    assert FAKE_TOKEN not in ws_content
    assert "dev@example.org" in ws_content

    env_example = Path(__file__).resolve().parents[1] / ".env.example"
    env_ex_text = env_example.read_text(encoding="utf-8")
    assert "GITHUB_TOKEN=\n" in env_ex_text or env_ex_text.endswith("GITHUB_TOKEN=")
    assert "ECOSYSTEMS_MAILTO=\n" in env_ex_text or env_ex_text.endswith("ECOSYSTEMS_MAILTO=")


@respx.mock
async def test_shadowed_warning_and_unavailable_keyring_via_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Saving to keyring while env/.env is active warns user clearly
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text(f"GITHUB_TOKEN={FAKE_TOKEN_DOTENV}\n", encoding="utf-8")
    kr = MemoryKeyringBackend(available=True)

    respx.get("https://api.github.com/rate_limit").mock(
        return_value=httpx.Response(
            200, json={"resources": {"core": {"remaining": 4900, "limit": 5000}}}
        )
    )
    app = create_app(
        settings=Settings(cache_path=tmp_path / "cache.db"),
        workspace=WorkspaceStore(tmp_path / "ws.json"),
        dotenv_path=dotenv_file,
        keyring_backend=kr,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE_URL
    ) as client:
        r_save = await client.post(
            "/api/credentials/github",
            json={"token": FAKE_TOKEN},
            headers={"Origin": ORIGIN},
        )
        assert r_save.status_code == 200
        body = r_save.json()
        assert body["saved"] is True
        assert body["shadowed"] is True
        assert "Archivo .env" in body["message"]
        assert "Elimina ese token para usar el guardado" in body["message"]
        assert body["env"]["github_token_source"] == "dotenv"
        assert FAKE_TOKEN not in r_save.text
        assert FAKE_TOKEN_DOTENV not in r_save.text

        # With env var overriding .env too
        monkeypatch.setenv("GITHUB_TOKEN", FAKE_TOKEN_ENV)
        r_meta = await client.get("/api/meta")
        assert r_meta.json()["env"]["github_token_source"] == "env"
        assert FAKE_TOKEN_ENV not in r_meta.text

    # 2. Keyring backend unavailable -> /api/meta reports keyring_available=False, POST returns 503
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    kr_down = MemoryKeyringBackend(available=False)
    app_down = create_app(
        settings=Settings(cache_path=tmp_path / "cache2.db"),
        workspace=WorkspaceStore(tmp_path / "ws2.json"),
        dotenv_path=tmp_path / "missing.env",
        keyring_backend=kr_down,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_down), base_url=BASE_URL
    ) as client:
        r_meta = await client.get("/api/meta")
        assert r_meta.status_code == 200
        assert r_meta.json()["env"]["keyring_available"] is False

        r_save = await client.post(
            "/api/credentials/github",
            json={"token": FAKE_TOKEN},
            headers={"Origin": ORIGIN},
        )
        assert r_save.status_code == 503
        assert "Almacén del sistema no disponible" in r_save.json()["detail"]
        assert FAKE_TOKEN not in r_save.text


def test_credentials_ui_write_only_markup_and_readme_cg06() -> None:
    root = Path(__file__).resolve().parents[1]
    views_js = (root / "src" / "copyrepo_ui" / "static" / "views.js").read_text(
        encoding="utf-8"
    )
    assert 'tokInput.type = "password"' in views_js
    assert 'tokInput.autocomplete = "off"' in views_js
    assert 'tokInput.value = ""' in views_js
    assert "keyring-unavailable-notice" in views_js

    readme_text = (root / "src" / "copyrepo_ui" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "CG-06" in readme_text
    assert "keyring" in readme_text
