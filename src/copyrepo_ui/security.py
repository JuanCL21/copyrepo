"""Strict loopback Host and Origin ASGI security middleware (zero CORS headers)."""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Receive, Scope, Send

from copyrepo_ui.messages import MESSAGES

_ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_IPV6_LOOPBACK_RE = re.compile(r"^\[::1\](?::([0-9]{1,5}))?$")


def parse_loopback_host(raw_host: str | None) -> tuple[str, int] | None:
    """Parse a Host/netloc string if and only if it targets loopback (127.0.0.1, localhost, [::1]).

    Returns (canonical_host, port_or_80) on valid loopback, or None on rejection.
    """
    if not raw_host:
        return None
    text = raw_host.strip().lower()
    if not text or any(ch.isspace() for ch in text) or "/" in text or "@" in text:
        return None

    if text.startswith("["):
        match = _IPV6_LOOPBACK_RE.match(text)
        if not match:
            return None
        port_str = match.group(1)
        if port_str is None:
            return ("[::1]", 80)
        port = int(port_str)
        if port < 1 or port > 65535:
            return None
        return ("[::1]", port)

    if ":" in text:
        host_part, port_part = text.split(":", 1)
        if ":" in port_part or not port_part.isdigit():
            return None
        port = int(port_part)
        if port < 1 or port > 65535:
            return None
    else:
        host_part = text
        port = 80

    if host_part not in _ALLOWED_LOOPBACK_HOSTS:
        return None
    return (host_part, port)


def is_matching_loopback_origin(
    raw_origin: str | None,
    expected_host_port: tuple[str, int],
) -> bool:
    """Verify Origin header is an http:// loopback origin matching the validated Host header."""
    if not raw_origin:
        return False
    origin_text = raw_origin.strip()
    if not origin_text or origin_text.lower() == "null":
        return False

    parsed = urlsplit(origin_text)
    if parsed.scheme.lower() != "http":
        return False
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        return False

    origin_hp = parse_loopback_host(parsed.netloc)
    if origin_hp is None:
        return False
    return origin_hp == expected_host_port


async def _send_forbidden(send: Send, detail: str) -> None:
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 403,
            "headers": [
                (b"content-type", b"application/json; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


class LoopbackSecurityMiddleware:
    """Pure ASGI middleware enforcing loopback Host on all routes and Origin on mutations."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
        host_values: list[str] = []
        origin_values: list[str] = []
        for k_bytes, v_bytes in raw_headers:
            k_low = k_bytes.lower()
            if k_low == b"host":
                host_values.append(v_bytes.decode("latin-1"))
            elif k_low == b"origin":
                origin_values.append(v_bytes.decode("latin-1"))

        if len(host_values) != 1:
            await _send_forbidden(send, MESSAGES["forbidden_host"])
            return

        host_hp = parse_loopback_host(host_values[0])
        if host_hp is None:
            await _send_forbidden(send, MESSAGES["forbidden_host"])
            return

        method = str(scope.get("method", "GET")).upper()
        if method in _MUTATING_METHODS:
            if len(origin_values) != 1 or not is_matching_loopback_origin(
                origin_values[0], host_hp
            ):
                await _send_forbidden(send, MESSAGES["forbidden_origin"])
                return

        await self.app(scope, receive, send)
