from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.application.backup_service import DailyBackupThread, get_backup_service
from app.application.content_factory import ContentFactoryService
from app.application.job_runner_service import get_job_runner
from app.config import settings
from app.infrastructure.db import Base, SessionLocal, engine, ensure_indexes, get_db
from app.infrastructure.seed_data import seed_database
from app.presentation.request_guard import guard_requests
from app.presentation.routers.api import router
from app.presentation.routers.vocab import vocab_router
from app.presentation.routers.vocab_course import vocab_course_router
from app.presentation.submit_once import submit_once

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
    daily_backup = DailyBackupThread(get_backup_service())
    daily_backup.start()
    try:
        yield
    finally:
        daily_backup.stop()
        get_job_runner().shutdown()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

# Each middleware wraps the ones above it: requests pass CORS, then the guard, then submit_once.
app.middleware("http")(submit_once)
# Registered before CORS so that CORS stays outermost and preflights are answered by it.
app.middleware("http")(guard_requests)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Accept", "X-Requested-With", "Idempotency-Key"],
)


@app.get("/health", tags=["ops"])
def root_health(db: Session = Depends(get_db)):
    """Lightweight health probe: the process is up and the database answers (full diagnostics at /api/health)."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check could not query the database")
        return JSONResponse(status_code=503, content={"status": "error", "service": settings.app_name})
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
