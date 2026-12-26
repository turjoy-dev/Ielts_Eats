"""One shape for errors: `detail` is always a sentence the learner can read.

Unexpected failures are caught inside the CORS layer, so the web app can show them instead of
reporting that the API can't be reached.
"""
from __future__ import annotations

import logging
import uuid

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("ielts_eats.api")


async def catch_errors(request: Request, call_next):
    try:
        response = await call_next(request)
    except OverflowError:
        # An id too large for the database: nothing can have it.
        response = JSONResponse(status_code=404, content={"detail": "Not found.", "code": "NOT_FOUND"})
    except Exception:
        error_id = uuid.uuid4().hex[:10]
        logger.exception("Unhandled exception [%s] on %s %s", error_id, request.method, request.url.path)
        response = JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "code": "INTERNAL_ERROR", "error_id": error_id},
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


async def readable_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    parts = []
    for error in errors:
        where = ".".join(str(p) for p in error.get("loc", ()) if p not in ("body", "query", "path"))
        parts.append(f"{where}: {error.get('msg', '')}" if where else str(error.get("msg", "")))
    return JSONResponse(
        status_code=422,
        content={"detail": "; ".join(parts), "code": "INVALID_REQUEST", "errors": jsonable_encoder(errors)},
    )
