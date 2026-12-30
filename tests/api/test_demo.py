"""POST /demo/reset always acts on data_demo/, whatever X-Data-Dir says."""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.services._db import reset_db_cache


@pytest.fixture(autouse=True)
def _fresh_db_cache():
    reset_db_cache()
    yield
    reset_db_cache()


def test_reset_ignores_data_dir_header(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "keep.txt").write_text("live")
    r = TestClient(app).post("/demo/reset", json={"confirm": True}, headers={"X-Data-Dir": "data"})
    assert r.status_code == 200
    assert "Demo Brokerage" in r.json()["portfolios"]
    assert (tmp_path / "data" / "keep.txt").read_text() == "live"
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == ["keep.txt"]
    assert (tmp_path / "data_demo" / "portfolios.parquet").exists()


def test_reset_then_screen_reads_new_demo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = TestClient(app)
    assert client.post("/demo/reset", json={"confirm": True}).status_code == 200
    r = client.get("/dashboard", headers={"X-Data-Dir": "data_demo"})
    assert r.status_code == 200


@pytest.mark.parametrize("kwargs", [
    {},                                                                # empty POST
    {"content": '{"confirm": true}', "headers": {"Content-Type": "text/plain"}},
    {"data": {"confirm": "true"}},                                     # HTML form
    {"json": {"confirm": False}},
])
def test_reset_needs_a_json_confirmation(tmp_path, monkeypatch, kwargs):
    """Only a JSON body {"confirm": true} resets: a cross-site page can't send
    that without the browser's preflight, which the API doesn't allow."""
    monkeypatch.chdir(tmp_path)
    r = TestClient(app).post("/demo/reset", **kwargs)
    assert r.status_code == 422
    assert not (tmp_path / "data_demo").exists()


def test_reset_respects_the_data_dir_allowlist(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("INVEST_MONITOR_ALLOWED_DATA_DIRS", "data")
    r = TestClient(app).post("/demo/reset", json={"confirm": True})
    assert r.status_code == 400
    assert "allowlist" in r.json()["detail"]
    assert not (tmp_path / "data_demo").exists()


def test_reset_is_rate_limited():
    from src.api import rate_limit as rl

    assert rl._is_limited("/demo/reset")
