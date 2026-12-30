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
    r = TestClient(app).post("/demo/reset", headers={"X-Data-Dir": "data"})
    assert r.status_code == 200
    assert "Demo Brokerage" in r.json()["portfolios"]
    assert (tmp_path / "data" / "keep.txt").read_text() == "live"
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == ["keep.txt"]
    assert (tmp_path / "data_demo" / "portfolios.parquet").exists()


def test_reset_then_screen_reads_new_demo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = TestClient(app)
    assert client.post("/demo/reset").status_code == 200
    r = client.get("/dashboard", headers={"X-Data-Dir": "data_demo"})
    assert r.status_code == 200
