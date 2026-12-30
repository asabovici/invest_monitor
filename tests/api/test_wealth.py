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


DEMO = {"X-Data-Dir": "data_demo"}


def _mc_body(client):
    d = client.get("/wealth/presets").json()[0]
    return {
        "method": "monte_carlo", "years_to_retirement": 10, "retirement_years": 30, "spending": 20_000,
        "num_simulations": 100, "returns_pct": d["returns_pct"], "vols_pct": d["vols_pct"],
        "correlations": d["correlations"],
    }


def test_projection_scope_and_errors(client):
    body = _mc_body(client)
    ok = client.post("/wealth/projection?portfolio=Demo%20Brokerage", json=body, headers=DEMO)
    assert ok.status_code == 200
    assert 0 <= ok.json()["survival"] <= 1
    assert client.post("/wealth/projection?portfolio=x&group=y", json=body, headers=DEMO).status_code == 400
    assert client.post("/wealth/projection?portfolio=Nope", json=body, headers=DEMO).status_code == 404
    assert client.post("/wealth/projection", json={**body, "num_simulations": 7}, headers=DEMO).status_code == 422
    assert client.post("/wealth/projection", json={**body, "tax_rate_pct": 70}, headers=DEMO).status_code == 422
    assert client.post("/wealth/projection", json={**body, "years_to_retirement": 50,
                                                   "retirement_years": 40}, headers=DEMO).status_code == 422


def test_projection_needs_its_method_settings(client):
    body = _mc_body(client)
    r = client.post("/wealth/projection", json={**body, "correlations": None}, headers=DEMO)
    assert r.status_code == 400
    missing_type = {**body, "returns_pct": {k: v for k, v in body["returns_pct"].items() if k != "CD"}}
    r = client.post("/wealth/projection", json=missing_type, headers=DEMO)
    assert r.status_code == 400 and "CD" in r.json()["detail"]


def test_projection_is_rate_limited():
    from src.api import rate_limit as rl

    assert rl._is_limited("/wealth/projection")
