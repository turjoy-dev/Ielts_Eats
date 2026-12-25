"""Sending the same submission again must not save a second attempt."""
from __future__ import annotations

import asyncio
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app.infrastructure.db import SessionLocal
from app.infrastructure.models import ReadingAttempt
from app.main import app

PATH = "/api/reading/tests/1/submit"
BODY = {"answers": {"1": "TRUE"}, "time_spent_seconds": 60, "part_index": None}


@pytest.fixture
def client():
    return TestClient(app)


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def _attempts() -> int:
    with SessionLocal() as db:
        return db.query(ReadingAttempt).count()


def test_a_resent_submission_returns_the_saved_result(client):
    before, key = _attempts(), _key()
    first = client.post(PATH, json=BODY, headers=key)
    # The clock may have moved on between the two tries.
    again = client.post(PATH, json={**BODY, "time_spent_seconds": 75}, headers=key)

    assert first.status_code == again.status_code == 200
    assert again.json() == first.json()
    assert again.headers["idempotent-replay"] == "true"
    assert "idempotent-replay" not in first.headers
    assert _attempts() == before + 1


def test_two_copies_sent_at_the_same_moment_save_one_attempt():
    before, key = _attempts(), _key()

    async def send_both():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
            return await asyncio.gather(*(c.post(PATH, json=BODY, headers=key) for _ in range(4)))

    results = asyncio.run(send_both())

    assert [r.status_code for r in results] == [200] * 4
    assert all(r.json() == results[0].json() for r in results)
    assert _attempts() == before + 1


def test_a_new_key_or_no_key_saves_a_new_attempt(client):
    before = _attempts()
    client.post(PATH, json=BODY, headers=_key())
    client.post(PATH, json=BODY, headers=_key())
    client.post(PATH, json=BODY)
    client.post(PATH, json=BODY)
    assert _attempts() == before + 4


def test_a_failed_submission_is_not_remembered(client):
    before, key = _attempts(), _key()
    assert client.post(PATH, json={"answers": "nonsense"}, headers=key).status_code == 422
    assert client.post(PATH, json=BODY, headers=key).status_code == 200
    assert _attempts() == before + 1


def test_one_key_on_two_tests_does_not_mix_their_results(client):
    before, key = _attempts(), _key()
    client.post(PATH, json=BODY, headers=key)
    other = client.post("/api/reading/tests/2/submit", json=BODY, headers=key)
    assert "idempotent-replay" not in other.headers
    assert _attempts() == before + 2


def test_an_oversized_key_is_refused(client):
    before = _attempts()
    assert client.post(PATH, json=BODY, headers={"Idempotency-Key": "x" * 101}).status_code == 400
    assert _attempts() == before


def test_the_web_app_may_send_the_key_but_other_sites_get_no_replay(client):
    preflight = client.options(
        PATH,
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,idempotency-key",
        },
    )
    assert preflight.status_code == 200

    key = _key()
    client.post(PATH, json=BODY, headers=key)
    assert client.post(PATH, json=BODY, headers={**key, "Origin": "https://evil.example"}).status_code == 403
