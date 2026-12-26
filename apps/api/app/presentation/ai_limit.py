"""Only a few AI requests run at the same time.

A button pressed again and again, or a script stuck in a loop, would otherwise use up a free AI quota.
"""
from __future__ import annotations

import re

from fastapi import Request
from fastapi.responses import JSONResponse

MAX_AI_AT_ONCE = 3

_AI_PATHS = re.compile(
    r"^/api/(writing/evaluate(-pair)?"
    r"|speaking/sessions/\d+/(turns|audio-turn)"
    r"|settings/ai/test(-chain)?"
    r"|planner/(generate-phased-plan|checkpoint/record)"
    r"|factory/(generate|build-from-open-source)"
    r"|vocab/active-check"
    r"|vocab-course/(day/\d+/cloze/generate|paragraph/evaluate))$"
)

_running = 0  # one worker process and one event loop, so a plain counter is enough


async def limit_ai(request: Request, call_next):
    global _running
    if request.method != "POST" or not _AI_PATHS.match(request.url.path):
        return await call_next(request)
    if _running >= MAX_AI_AT_ONCE:
        return JSONResponse(
            status_code=429,
            content={
                "detail": "The AI is still working on your earlier requests. Wait a moment, then try again.",
                "code": "AI_BUSY",
            },
        )
    _running += 1
    try:
        return await call_next(request)
    finally:
        _running -= 1
