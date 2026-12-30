"""HTTP semantics for /wealth."""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_get_presets(client):
    r = client.get("/wealth/presets")
    assert r.status_code == 200
    assert len(r.json()) == 7
    assert r.json()[0]["name"] == "Default (forward-looking)"
