"""CLI launcher for CopyRepo local Web UI (strict 127.0.0.1 bind, port check, Ctrl+C cleanup)."""

from __future__ import annotations

import argparse
import asyncio
import socket
import sys
import threading
import webbrowser
from collections.abc import Sequence

import uvicorn

from copyrepo.config import Settings, configure_stderr_logging

from copyrepo_ui.app import create_app
from copyrepo_ui.jobs import AuditJobManager
from copyrepo_ui.messages import MESSAGES
from copyrepo_ui.workspace import WorkspaceStore

BIND_HOST = "127.0.0.1"


def is_port_available(port: int, host: str = BIND_HOST) -> bool:
    """Return True if *host:port* can be bound cleanly (no SO_REUSEADDR on Windows)."""
    if port < 1 or port > 65535:
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="copyrepo-ui",
        description="Inicia la interfaz web local de CopyRepo en http://127.0.0.1:<puerto>.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Puerto local en 127.0.0.1 (por defecto: 8765).",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="No abrir automáticamente el navegador al iniciar.",
    )
    return parser


async def _serve(port: int, *, open_browser: bool, settings: Settings) -> int:
    store = WorkspaceStore()
    jobs = AuditJobManager(settings=settings, workspace=store)
    app = create_app(settings=settings, workspace=store, job_manager=jobs)

    config = uvicorn.Config(
        app=app,
        host=BIND_HOST,
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    url = f"http://{BIND_HOST}:{port}"
    sys.stdout.write(f"CopyRepo UI escuchando en {url} (Ctrl+C para salir)\n")
    sys.stdout.flush()

    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        await server.serve()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await jobs.shutdown()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    settings = Settings.from_env()
    configure_stderr_logging(settings.log_level)

    parser = build_parser()
    args = parser.parse_args(argv)

    if not is_port_available(args.port, BIND_HOST):
        sys.stderr.write(MESSAGES["port_in_use"].format(port=args.port) + "\n")
        return 1

    try:
        return asyncio.run(
            _serve(args.port, open_browser=not args.no_open, settings=settings)
        )
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
