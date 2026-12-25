"""Bounded inputs, an honest health check, and transcription that does not stall the server."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.application.speaking_service import SpeakingService
from app.infrastructure.db import get_db
from app.main import app
from app.presentation.routers.vocab import VocabTestAnswerItem, VocabTestGenerateRequest, VocabTestSubmitRequest
from app.presentation.schemas import FactoryImportRequest, OpenSourceBuildRequest


@pytest.mark.parametrize(
    "build",
    [
        lambda: OpenSourceBuildRequest(module="reading", topic="rivers", model_override="m" * 201),
        lambda: FactoryImportRequest(module="reading", data={"text": "x" * (5 * 1024 * 1024)}),
        lambda: VocabTestGenerateRequest(topic="t" * 65),
        lambda: VocabTestAnswerItem(vocab_id=1, selected_answer="a" * 501),
        lambda: VocabTestSubmitRequest(topic="t" * 65, answers=[{"vocab_id": 1}]),
    ],
)
def test_oversized_fields_are_rejected(build):
    with pytest.raises(ValidationError):
        build()


def test_health_reports_a_broken_database():
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("disk gone")

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    try:
        response = TestClient(app).get("/health")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 503
    assert response.json()["status"] == "error"


def test_transcription_runs_off_the_event_loop():
    seen: dict[str, int] = {}

    class Stt:
        def is_available(self):
            return True

        def transcribe_file(self, _path):
            seen["worker"] = threading.get_ident()
            return SimpleNamespace(transcript="", word_timestamps=[], duration_seconds=0)

    class Db:
        def get(self, *_args):
            return SimpleNamespace(id=1)

    async def run():
        seen["loop"] = threading.get_ident()
        service = SpeakingService(grader=None, stt=Stt())
        with pytest.raises(ValueError, match="Transcript is empty"):
            await service.evaluate_turn(
                Db(), session_id=1, part=1, question_text="Q?", transcript="", audio_path="a.wav", duration_seconds=1
            )

    asyncio.run(run())

    assert seen["worker"] != seen["loop"]
