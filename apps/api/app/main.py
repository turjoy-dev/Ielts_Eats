from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.application.content_factory import ContentFactoryService
from app.application.job_runner_service import get_job_runner
from app.config import settings
from app.infrastructure.db import Base, SessionLocal, engine, ensure_indexes
from app.infrastructure.seed_data import seed_database
from app.presentation.request_guard import guard_requests
from app.presentation.routers.api import router
from app.presentation.routers.vocab import vocab_router
from app.presentation.routers.vocab_course import vocab_course_router

logger = logging.getLogger("ielts_eats.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_indexes(engine)
    db = SessionLocal()
    try:
        seed_database(db)
        ContentFactoryService().sync_app_db_ids(db)
    finally:
        db.close()
    try:
        yield
    finally:
        get_job_runner().shutdown()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

# Registered before CORS so that CORS stays outermost and preflights are answered by it.
app.middleware("http")(guard_requests)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Accept", "X-Requested-With"],
)


@app.get("/health", tags=["ops"])
def root_health() -> dict[str, str]:
    """Lightweight top-level liveness probe (full diagnostics at /api/health)."""
    return {"status": "ok", "service": settings.app_name}


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log unexpected server errors safely without exposing raw stack traces to clients."""
    error_id = uuid.uuid4().hex[:10]
    logger.exception(
        "Unhandled exception [%s] on %s %s",
        error_id,
        request.method,
        request.url.path,
        exc_info=exc,
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "code": "INTERNAL_ERROR",
            "error_id": error_id,
        },
    )


app.include_router(router)
app.include_router(vocab_router)
app.include_router(vocab_course_router)
