"""Keeps other websites away from this login-free local API.

CORS only stops a page from *reading* a response; the request still runs. So:
- a Host we do not recognise is refused (blocks DNS rebinding), and
- a write sent by a page other than ours is refused (blocks cross-site request forgery).
"""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import JSONResponse

from app.config import settings

_READ_ONLY_METHODS = {"GET", "HEAD", "OPTIONS"}


def _hostname(host_header: str) -> str | None:
    try:
        return urlsplit(f"//{host_header}").hostname
    except ValueError:
        return None


async def guard_requests(request: Request, call_next):
    host = request.headers.get("host", "")
    if _hostname(host) not in settings.allowed_hosts:
        return JSONResponse(status_code=400, content={"detail": "Unrecognised Host header.", "code": "BAD_HOST"})

    # Browsers send Origin on every cross-site write; scripts and curl send none.
    origin = request.headers.get("origin")
    if (
        origin is not None
        and request.method not in _READ_ONLY_METHODS
        and origin not in settings.cors_origins
        and origin != f"{request.url.scheme}://{host}"  # the API's own /docs page
    ):
        return JSONResponse(status_code=403, content={"detail": "Cross-site request refused.", "code": "BAD_ORIGIN"})

    return await call_next(request)
