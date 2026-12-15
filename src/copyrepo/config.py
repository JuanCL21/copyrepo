"""Runtime configuration, pure-stdlib .env loader, and strict stderr-only logging."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field


def project_root() -> Path:
    """Return the repository root directory containing pyproject.toml."""
    return Path(__file__).resolve().parents[2]


def load_dotenv_file(dotenv_path: Path | None = None) -> dict[str, str]:
    """Parse a .env file using stdlib only and populate missing os.environ entries.

    Never overrides variables already present in os.environ.
    """
    path = dotenv_path if dotenv_path is not None else project_root() / ".env"
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded

    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return loaded

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue

        val = value.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        elif " #" in val:
            val = val.split(" #", 1)[0].strip()

        if key not in os.environ or not os.environ[key]:
            if val:
                os.environ[key] = val
                loaded[key] = val

    return loaded


def _env_str(*names: str, default: str | None = None) -> str | None:
    for name in names:
        raw = os.getenv(name)
        if raw is not None and raw.strip():
            return raw.strip()
    return default


def _env_int(*names: str, default: int) -> int:
    raw = _env_str(*names)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(*names: str, default: float) -> float:
    raw = _env_str(*names)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


class Settings(BaseModel):
    """Application settings loaded from environment variables (with .env fallback)."""

    github_token: str | None = Field(default=None)
    ecosystems_mailto: str | None = Field(default=None)
    cache_path: Path = Field(
        default_factory=lambda: Path("~/.cache/copyrepo/cache.db").expanduser()
    )
    cache_ttl_seconds: int = Field(default=86400, ge=0)
    http_timeout_seconds: float = Field(default=8.0, gt=0.0)
    max_concurrency: int = Field(default=6, ge=1, le=32)
    log_level: str = Field(default="WARNING")
    github_api_base: str = Field(default="https://api.github.com")
    depsdev_api_base: str = Field(default="https://api.deps.dev/v3")
    ecosystems_api_base: str = Field(default="https://packages.ecosyste.ms/api/v1")
    max_output_chars: int = Field(default=1800, ge=400, le=4000)
    max_age_days: int = Field(default=540, ge=1)
    user_agent: str = Field(default="copyrepo/0.3.0")

    @classmethod
    def from_env(cls, dotenv_path: Path | None = None) -> Settings:
        """Load optional .env file and build Settings from process environment."""
        load_dotenv_file(dotenv_path)

        raw_cache = _env_str(
            "COPYREPO_CACHE_PATH",
            "REPO_AUDITOR_CACHE_PATH",
            default="~/.cache/copyrepo/cache.db",
        )
        assert raw_cache is not None
        cache_path = Path(raw_cache).expanduser()

        log_level = (
            _env_str(
                "COPYREPO_LOG_LEVEL",
                "REPO_AUDITOR_LOG_LEVEL",
                default="WARNING",
            )
            or "WARNING"
        ).upper()

        return cls(
            github_token=_env_str("GITHUB_TOKEN"),
            ecosystems_mailto=_env_str("ECOSYSTEMS_MAILTO"),
            cache_path=cache_path,
            cache_ttl_seconds=_env_int(
                "COPYREPO_CACHE_TTL_SECONDS",
                "REPO_AUDITOR_CACHE_TTL_SECONDS",
                default=86400,
            ),
            http_timeout_seconds=_env_float(
                "COPYREPO_HTTP_TIMEOUT_SECONDS",
                "REPO_AUDITOR_HTTP_TIMEOUT_SECONDS",
                default=8.0,
            ),
            max_concurrency=_env_int(
                "COPYREPO_MAX_CONCURRENCY",
                "REPO_AUDITOR_MAX_CONCURRENCY",
                default=6,
            ),
            max_age_days=_env_int(
                "COPYREPO_MAX_AGE_DAYS",
                default=540,
            ),
            log_level=log_level,
        )


def configure_stderr_logging(level: str = "WARNING") -> logging.Logger:
    """Configure package logger to write strictly to sys.stderr (MCP stdio hygiene)."""
    logger = logging.getLogger("copyrepo")
    numeric_level = getattr(logging, level.upper(), logging.WARNING)
    logger.setLevel(numeric_level)
    logger.propagate = False

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        logger.addHandler(handler)
    else:
        for handler in logger.handlers:
            if isinstance(handler, logging.StreamHandler):
                handler.stream = sys.stderr

    return logger
