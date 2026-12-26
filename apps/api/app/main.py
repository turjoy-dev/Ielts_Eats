from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.application.backup_service import DailyBackupThread, get_backup_service
from app.application.content_factory import ContentFactoryService
from app.application.job_runner_service import get_job_runner
from app.config import LOG_PATH, settings
from app.infrastructure.db import Base, SessionLocal, engine, ensure_indexes, get_db
from app.infrastructure.seed_data import seed_database
from app.presentation.ai_limit import limit_ai
from app.presentation.errors import catch_errors, readable_validation_error
from app.presentation.request_guard import guard_requests
from app.presentation.routers.api import router
from app.presentation.routers.vocab import vocab_router
from app.presentation.routers.vocab_course import vocab_course_router
from app.presentation.submit_once import submit_once

logger = logging.getLogger("ielts_eats.api")


def _log_to_file() -> logging.Handler:
    """Keep warnings and errors after the launcher's window has closed (at most about 4 MB)."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setLevel(logging.WARNING)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    for name in ("ielts_eats", "app", "uvicorn.error"):
        logging.getLogger(name).addHandler(handler)
    return handler


def _stop_logging_to_file(handler: logging.Handler) -> None:
    for name in ("ielts_eats", "app", "uvicorn.error"):
        logging.getLogger(name).removeHandler(handler)
    handler.close()



@asynccontextmanager
async def lifespan(_app: FastAPI):
    log_file = _log_to_file()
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
        _stop_logging_to_file(log_file)


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

# Each middleware wraps the ones above it: requests pass CORS, catch_errors, the guard, submit_once,
# then the AI limit (innermost, so copies of one submission are not counted twice).
app.middleware("http")(limit_ai)
app.middleware("http")(submit_once)
# Registered before CORS so that CORS stays outermost and preflights are answered by it.
app.middleware("http")(guard_requests)
app.middleware("http")(catch_errors)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Accept", "X-Requested-With", "Idempotency-Key"],
)


app.add_exception_handler(RequestValidationError, readable_validation_error)


@app.get("/health", tags=["ops"])
def root_health(db: Session = Depends(get_db)):
    """Lightweight health probe: the process is up and the database answers (full diagnostics at /api/health)."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check could not query the database")
        return JSONResponse(status_code=503, content={"status": "error", "service": settings.app_name})
    return {"status": "ok", "service": settings.app_name}


app.include_router(router)
app.include_router(vocab_router)
app.include_router(vocab_course_router)
