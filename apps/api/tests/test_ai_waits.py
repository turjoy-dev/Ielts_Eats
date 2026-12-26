"""Waiting for the AI, a voice or a website can take minutes and must not tie up the server.

The database pool holds 15 connections. Requests that kept theirs while waiting used them all up,
and then every other request, health check included, waited too.
"""
from __future__ import annotations

import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from app.application.content_factory import ContentFactoryService
from app.config import LOG_PATH
from app.infrastructure.db import engine
from app.main import app
from app.presentation import ai_limit
from app.presentation.routers.api import get_audio_svc, get_factory_service
from app.presentation.routers.vocab import get_vocab_ollama


class Waits:
    """Stands in for everything slow, and notes how many connections are in use while it is awaited."""

    def __init__(self):
        self.in_use: list[int] = []

    def note(self):
        self.in_use.append(engine.pool.checkedout())

    async def _generate_json(self, model, system_prompt, user_prompt):
        self.note()
        return {}

    async def generate_json_with_meta(self, **_):
        self.note()
        return {}, {"provider_used": "ollama", "provider_label": "Local Ollama", "model_used": "stub", "failover_events": []}

    async def build_part_audio_manifest(self, **_):
        self.note()
        return {}

    def website(self, request: httpx.Request) -> httpx.Response:
        self.note()
        article = "A city is a large settlement where many people live and work together. " * 40
        if "rest_v1" in request.url.path:
            return httpx.Response(200, json={"title": "City", "extract": article})
        return httpx.Response(200, json={"query": {"pages": {"1": {"title": "City", "extract": article}}}})


@pytest.fixture
def waits():
    stub = Waits()
    app.dependency_overrides[get_factory_service] = lambda: ContentFactoryService(
        ollama=stub, http_transport=httpx.MockTransport(stub.website)
    )
    app.dependency_overrides[get_vocab_ollama] = lambda: stub
    app.dependency_overrides[get_audio_svc] = lambda: stub
    yield stub
    app.dependency_overrides.clear()


def _vocab_id(client: TestClient) -> int:
    return client.get("/api/vocab/items?page_size=1").json()["items"][0]["id"]


SLOW_REQUESTS = {
    "generate a test": lambda c: c.post("/api/factory/generate", json={"module": "speaking", "theme": "city life"}),
    "build from a website": lambda c: c.post(
        "/api/factory/build-from-open-source", json={"module": "speaking", "topic": "City", "source": "wikipedia"}
    ),
    "check a sentence": lambda c: c.post(
        "/api/vocab/active-check",
        json={"vocab_id": _vocab_id(c), "user_sentence": "The city made a significant investment in buses."},
    ),
    "prepare listening audio": lambda c: c.post("/api/listening/1/part/1/audio-manifest"),
}


@pytest.mark.parametrize("name", SLOW_REQUESTS)
def test_no_database_connection_is_held_while_waiting(name, waits):
    with TestClient(app) as client:
        response = SLOW_REQUESTS[name](client)
    assert response.status_code < 500
    assert waits.in_use, "the slow step was never reached"
    assert set(waits.in_use) == {0}


@pytest.mark.parametrize(
    "path", ["/api/factory/generate", "/api/factory/build-from-open-source", "/api/vocab/active-check"]
)
def test_every_ai_route_counts_toward_the_limit(path, monkeypatch):
    monkeypatch.setattr(ai_limit, "_running", ai_limit.MAX_AI_AT_ONCE)
    with TestClient(app) as client:
        response = client.post(path, json={})
    assert response.status_code == 429


def test_errors_show_in_the_server_window_and_in_the_log_file(capsys):
    with TestClient(app):
        logging.getLogger("ielts_eats.api").error("visible-in-both-places")
    assert "visible-in-both-places" in capsys.readouterr().err
    assert "visible-in-both-places" in LOG_PATH.read_text(encoding="utf-8")
