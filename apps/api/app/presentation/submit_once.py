"""Saves a submission once, however many times it arrives.

If the answer to a submission is lost on the way back, the learner submits again. The web app sends the
same Idempotency-Key with every try, so a repeat gets the first result instead of a second attempt.

Copies that arrive together wait for each other in this process, which is how the API runs (one worker).
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete
from starlette.concurrency import run_in_threadpool

from app.infrastructure.db import SessionLocal
from app.infrastructure.models import SavedSubmission

logger = logging.getLogger("ielts_eats.api")

MAX_KEY_LENGTH = 100
KEEP_FOR = timedelta(days=2)  # longer than the web app reuses a key

_running: dict[str, tuple[asyncio.Lock, int]] = {}


@asynccontextmanager
async def _one_at_a_time(submission: str):
    lock, users = _running.get(submission, (asyncio.Lock(), 0))
    _running[submission] = (lock, users + 1)
    try:
        async with lock:
            yield
    finally:
        lock, users = _running[submission]
        if users == 1:
            del _running[submission]
        else:
            _running[submission] = (lock, users - 1)


def _load(submission: str) -> tuple[int, str] | None:
    with SessionLocal() as db:
        row = db.get(SavedSubmission, submission)
        return (row.status_code, row.body) if row else None


def _store(submission: str, status_code: int, body: str) -> None:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.execute(delete(SavedSubmission).where(SavedSubmission.created_at < now - KEEP_FOR))
        db.merge(SavedSubmission(submission=submission, status_code=status_code, body=body, created_at=now))
        db.commit()


async def _quietly(action, *args):
    """A problem with this table must never stop the learner's work from being saved."""
    try:
        return await run_in_threadpool(action, *args)
    except Exception:
        logger.exception("Could not use the saved-submissions table")
        return None


async def submit_once(request: Request, call_next):
    key = request.headers.get("idempotency-key")
    if key is None or request.method != "POST":
        return await call_next(request)
    if not 0 < len(key) <= MAX_KEY_LENGTH:
        return JSONResponse(status_code=400, content={"detail": "Invalid Idempotency-Key header.", "code": "BAD_KEY"})

    submission = f"{request.url.path} {key}"
    async with _one_at_a_time(submission):
        saved = await _quietly(_load, submission)
        if saved:
            status_code, body = saved
            return Response(body, status_code, {"Idempotent-Replay": "true"}, "application/json")

        response = await call_next(request)
        if not 200 <= response.status_code < 300:
            return response  # nothing was saved, so the next try must run
        body = b"".join([chunk async for chunk in response.body_iterator])
        await _quietly(_store, submission, response.status_code, body.decode("utf-8"))
        return Response(body, response.status_code, dict(response.headers))
