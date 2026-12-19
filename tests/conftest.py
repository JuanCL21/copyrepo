"""Hermetic test fixtures: isolate process env and forbid touching the real OS keyring."""

from __future__ import annotations

import pytest

from copyrepo_ui import credentials as ui_credentials
from copyrepo_ui.credentials import MemoryKeyringBackend, SystemKeyringBackend


def _forbid_real_keyring(*_args: object, **_kwargs: object) -> object:
    raise AssertionError(
        "Hermetic test guard: tests must never touch SystemKeyringBackend or the real OS keyring."
    )


@pytest.fixture(autouse=True)
def _hermetic_credentials_env(monkeypatch: pytest.MonkeyPatch) -> MemoryKeyringBackend:
    """Strip host GITHUB_TOKEN/ECOSYSTEMS_MAILTO and force in-memory keyring for every test."""
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("ECOSYSTEMS_MAILTO", raising=False)

    memory_kr = MemoryKeyringBackend(available=True)

    # Default backend factory used by create_app, AuditJobManager, and resolve_credentials
    monkeypatch.setattr(
        ui_credentials, "default_keyring_backend", lambda: memory_kr
    )
    # Also patch direct references imported into app.py and jobs.py
    from copyrepo_ui import app as ui_app
    from copyrepo_ui import jobs as ui_jobs

    monkeypatch.setattr(ui_app, "default_keyring_backend", lambda: memory_kr)
    monkeypatch.setattr(ui_jobs, "default_keyring_backend", lambda: memory_kr)

    # Hard guard: fail immediately if any code reaches SystemKeyringBackend or real keyring
    for attr in ("is_available", "get_password", "set_password", "delete_password"):
        monkeypatch.setattr(SystemKeyringBackend, attr, _forbid_real_keyring)

    try:
        import keyring

        for attr in ("get_keyring", "get_password", "set_password", "delete_password"):
            monkeypatch.setattr(keyring, attr, _forbid_real_keyring)
    except ImportError:
        pass

    return memory_kr
