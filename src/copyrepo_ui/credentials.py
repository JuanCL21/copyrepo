"""Write-only GitHub credential management via OS keyring with strict priority resolution.

Priority order for GITHUB_TOKEN:
    1. Process environment variable (env)
    2. Project .env file (dotenv)
    3. OS credential store via keyring (service="copyrepo", username="GITHUB_TOKEN")

Secret values are NEVER returned in HTTP payloads, error messages, exceptions, or logs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

import httpx

from copyrepo.config import Settings, project_root

from copyrepo_ui.messages import MESSAGES
from copyrepo_ui.workspace import WorkspaceStore

KEYRING_SERVICE = "copyrepo"
KEYRING_USERNAME = "GITHUB_TOKEN"

TokenSource = Literal["env", "dotenv", "keyring", "none"]
MailtoSource = Literal["env", "dotenv", "workspace", "none"]

SOURCE_LABELS: dict[TokenSource, str] = {
    "env": "Variable de entorno",
    "dotenv": "Archivo .env",
    "keyring": "Almacén del sistema",
    "none": "No configurado",
}


class TokenFormatError(ValueError):
    """Raised when a submitted token fails ASCII / whitespace / control-char validation."""


class InvalidGitHubTokenError(RuntimeError):
    """Raised when GitHub rejects a token or does not apply authenticated quota (>60/h)."""


class GitHubNetworkError(RuntimeError):
    """Raised when GitHub cannot be reached during live token verification (HTTP 503)."""


class KeyringUnavailableError(RuntimeError):
    """Raised when no usable OS keyring backend is available."""


class KeyringBackend(Protocol):
    """Minimal injectable interface over python-keyring for production and in-memory tests."""

    def is_available(self) -> bool: ...

    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...

    def delete_password(self, service: str, username: str) -> bool: ...


class SystemKeyringBackend:
    """Production adapter over `keyring` that degrades cleanly if no OS backend exists."""

    def is_available(self) -> bool:
        try:
            import keyring
            from keyring.backends import fail as fail_backend

            backend = keyring.get_keyring()
            if isinstance(backend, fail_backend.Keyring):
                return False
            # Also reject null/chainer with no viable backend
            priority = getattr(backend, "priority", 0)
            if isinstance(priority, (int, float)) and priority < 0:
                return False
            return True
        except Exception:
            return False

    def get_password(self, service: str, username: str) -> str | None:
        if not self.is_available():
            return None
        try:
            import keyring

            val = keyring.get_password(service, username)
            return val.strip() if isinstance(val, str) and val.strip() else None
        except Exception:
            return None

    def set_password(self, service: str, username: str, password: str) -> None:
        if not self.is_available():
            raise KeyringUnavailableError(MESSAGES["keyring_unavailable"])
        try:
            import keyring

            keyring.set_password(service, username, password)
        except KeyringUnavailableError:
            raise
        except Exception as exc:
            raise KeyringUnavailableError(MESSAGES["keyring_unavailable"]) from exc

    def delete_password(self, service: str, username: str) -> bool:
        if not self.is_available():
            return False
        try:
            import keyring
            from keyring.errors import PasswordDeleteError

            try:
                keyring.delete_password(service, username)
                return True
            except PasswordDeleteError:
                return False
        except Exception:
            return False


class MemoryKeyringBackend:
    """In-memory fake keyring backend for deterministic, secret-free unit tests."""

    def __init__(self, *, available: bool = True) -> None:
        self._available = available
        self._store: dict[tuple[str, str], str] = {}

    def is_available(self) -> bool:
        return self._available

    def get_password(self, service: str, username: str) -> str | None:
        if not self._available:
            return None
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        if not self._available:
            raise KeyringUnavailableError(MESSAGES["keyring_unavailable"])
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> bool:
        if not self._available:
            return False
        return self._store.pop((service, username), None) is not None


def default_keyring_backend() -> KeyringBackend:
    """Return the default OS keyring backend (patched in tests/conftest.py for hermetic tests)."""
    return SystemKeyringBackend()


def validate_github_token_format(raw_token: object) -> str:
    """Validate token contains only printable non-whitespace ASCII characters.

    Never includes the token value in any raised exception message.
    """
    if not isinstance(raw_token, str) or not raw_token:
        raise TokenFormatError(MESSAGES["token_malformed"])
    for ch in raw_token:
        code = ord(ch)
        if code <= 0x20 or code >= 0x7F:
            raise TokenFormatError(MESSAGES["token_malformed"])
    return raw_token


def parse_dotenv_readonly(dotenv_path: Path | None = None) -> dict[str, str]:
    """Read key=value entries from .env without mutating os.environ."""
    path = dotenv_path if dotenv_path is not None else (project_root() / ".env")
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return values

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        val = raw_val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()
        if val:
            values[key] = val
    return values


@dataclass(frozen=True)
class ResolvedCredentials:
    github_token: str | None
    github_token_source: TokenSource
    keyring_available: bool
    keyring_has_token: bool
    ecosystems_mailto: str | None
    ecosystems_mailto_source: MailtoSource
    dotenv_present: bool


def resolve_credentials(
    *,
    workspace: WorkspaceStore | None = None,
    dotenv_path: Path | None = None,
    keyring_backend: KeyringBackend | None = None,
    environ: dict[str, str] | None = None,
) -> ResolvedCredentials:
    """Resolve GITHUB_TOKEN (env > .env > keyring) and ECOSYSTEMS_MAILTO (env > .env > workspace)."""
    env_map = os.environ if environ is None else environ
    env_file = dotenv_path if dotenv_path is not None else (project_root() / ".env")
    dotenv_present = env_file.is_file()
    dotenv_vals = parse_dotenv_readonly(env_file) if dotenv_present else {}

    kr = keyring_backend if keyring_backend is not None else default_keyring_backend()
    kr_available = kr.is_available()
    kr_token = kr.get_password(KEYRING_SERVICE, KEYRING_USERNAME) if kr_available else None
    kr_has_token = bool(kr_token)

    env_gh = str(env_map.get("GITHUB_TOKEN") or "").strip() or None
    dotenv_gh = dotenv_vals.get("GITHUB_TOKEN") or None

    if env_gh:
        gh_token: str | None = env_gh
        gh_source: TokenSource = "env"
    elif dotenv_gh:
        gh_token = dotenv_gh
        gh_source = "dotenv"
    elif kr_token:
        gh_token = kr_token
        gh_source = "keyring"
    else:
        gh_token = None
        gh_source = "none"

    env_mail = str(env_map.get("ECOSYSTEMS_MAILTO") or "").strip() or None
    dotenv_mail = dotenv_vals.get("ECOSYSTEMS_MAILTO") or None
    ws_mail: str | None = None
    if workspace is not None:
        raw_ws_mail = str(workspace.get_defaults().get("ecosystems_mailto") or "").strip()
        ws_mail = raw_ws_mail or None

    if env_mail:
        mail_val: str | None = env_mail
        mail_source: MailtoSource = "env"
    elif dotenv_mail:
        mail_val = dotenv_mail
        mail_source = "dotenv"
    elif ws_mail:
        mail_val = ws_mail
        mail_source = "workspace"
    else:
        mail_val = None
        mail_source = "none"

    return ResolvedCredentials(
        github_token=gh_token,
        github_token_source=gh_source,
        keyring_available=kr_available,
        keyring_has_token=kr_has_token,
        ecosystems_mailto=mail_val,
        ecosystems_mailto_source=mail_source,
        dotenv_present=dotenv_present,
    )


def build_effective_settings(
    base_settings: Settings | None = None,
    *,
    workspace: WorkspaceStore | None = None,
    dotenv_path: Path | None = None,
    keyring_backend: KeyringBackend | None = None,
    environ: dict[str, str] | None = None,
) -> tuple[Settings, ResolvedCredentials]:
    """Build a Settings instance populated with the effective credentials without touching core."""
    cfg = base_settings or Settings.from_env(dotenv_path=dotenv_path)
    resolved = resolve_credentials(
        workspace=workspace,
        dotenv_path=dotenv_path,
        keyring_backend=keyring_backend,
        environ=environ,
    )
    effective = cfg.model_copy(
        update={
            "github_token": resolved.github_token,
            "ecosystems_mailto": resolved.ecosystems_mailto,
        }
    )
    return effective, resolved


@dataclass(frozen=True)
class TokenVerificationResult:
    rate_remaining: int
    rate_limit: int


async def verify_github_token(
    token: str,
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
) -> TokenVerificationResult:
    """Verify a GitHub token against GET /rate_limit (requires HTTP 200 and limit > 60).

    Status semantics:
      - Timeout / network error / 5xx / 429 -> GitHubNetworkError (HTTP 503)
      - 403 with X-RateLimit-Remaining: 0 -> GitHubNetworkError (HTTP 503, quota exhausted)
      - 401 / other 4xx / 200 with limit <= 60 -> InvalidGitHubTokenError (HTTP 400)
    """
    url = f"{settings.github_api_base.rstrip('/')}/rate_limit"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": settings.user_agent,
        "Authorization": f"Bearer {token}",
    }

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=settings.http_timeout_seconds)
    try:
        try:
            response = await http_client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            raise GitHubNetworkError(MESSAGES["token_network_error"]) from exc
    finally:
        if owns_client:
            await http_client.aclose()

    status = response.status_code
    if status >= 500 or status == 429:
        raise GitHubNetworkError(MESSAGES["token_network_error"])
    if status == 403:
        rem_hdr = str(response.headers.get("x-ratelimit-remaining") or "").strip()
        if rem_hdr == "0":
            raise GitHubNetworkError(MESSAGES["token_rate_limited"])
        raise InvalidGitHubTokenError(MESSAGES["token_invalid"])
    if status == 401 or status != 200:
        raise InvalidGitHubTokenError(MESSAGES["token_invalid"])

    try:
        payload = response.json()
    except ValueError as exc:
        raise InvalidGitHubTokenError(MESSAGES["token_invalid"]) from exc

    core = payload.get("resources", {}).get("core", {}) if isinstance(payload, dict) else {}
    limit = core.get("limit")
    remaining = core.get("remaining")
    if not isinstance(limit, int) or limit <= 60 or not isinstance(remaining, int):
        raise InvalidGitHubTokenError(MESSAGES["token_invalid"])

    return TokenVerificationResult(rate_remaining=remaining, rate_limit=limit)
