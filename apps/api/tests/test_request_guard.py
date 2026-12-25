"""Other websites must not be able to read from or write to the local API."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app, base_url="http://127.0.0.1:8000")
# Toggling a task that does not exist answers 404, so 404 means the request got through the guard.
WRITE = "/api/planner/tasks/999999/toggle"


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "127.0.0.1.evil.example", "[bad"])
def test_foreign_host_is_refused_even_for_reads(host: str):
    """DNS rebinding: the attacker's name resolves to 127.0.0.1 but the Host header gives it away."""
    assert client.get("/api/backup/download", headers={"Host": host}).status_code == 400


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "LOCALHOST", "[::1]:8000"])
def test_loopback_hosts_are_served(host: str):
    assert client.get("/health", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "http://127.0.0.1:5500", "null"])
def test_cross_site_writes_are_refused(origin: str):
    assert client.post(WRITE, headers={"Origin": origin}).status_code == 403


def test_cross_site_restore_upload_is_refused():
    response = client.post(
        "/api/backup/restore?preview_only=false",
        headers={"Origin": "https://evil.example"},
        files={"file": ("b.zip", b"not a zip", "application/zip")},
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:3000",  # the web app
        "http://localhost:3000",
        "http://127.0.0.1:8000",  # the API's own /docs page
    ],
)
def test_writes_from_our_own_pages_get_through(origin: str):
    assert client.post(WRITE, headers={"Origin": origin}).status_code == 404


def test_writes_without_an_origin_get_through():
    """Scripts and curl send no Origin. Browsers always send one on cross-site writes."""
    assert client.post(WRITE).status_code == 404
