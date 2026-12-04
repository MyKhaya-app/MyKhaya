"""Regression coverage for the FastAPI/OpenTelemetry request boundary."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def configured_legal_test_baseline() -> None:
    """This isolated framework test does not need the database baseline."""


def test_minimal_request_does_not_break_fastapi_telemetry() -> None:
    """A normal request must not fail in FastAPI's telemetry middleware."""
    app = FastAPI()
    app.add_api_route("/health", lambda: {"ok": True})

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
