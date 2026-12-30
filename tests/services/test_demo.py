"""Tests for the demo dataset: src/demo.py seed/reset and services.demo.

Everything runs in tmp_path; the real data_demo/ is never touched.
"""

import pytest

from src import demo
from src.services._db import reset_db_cache


@pytest.fixture(autouse=True)
def _fresh_db_cache():
    reset_db_cache()
    yield
    reset_db_cache()


def test_seed_calculates_metrics(tmp_path):
    db = demo.seed(str(tmp_path / "data_demo"))
    m = db.get_daily_portfolio_metrics()
    assert set(m["portfolio_name"]) == set(demo.DEMO_PORTFOLIOS)


def test_reset_keeps_sector_betas_only(tmp_path):
    d = tmp_path / "data_demo"
    demo.seed(str(d))
    (d / "sector_betas.parquet").write_bytes(b"x")  # stand-in; only presence matters
    demo.reset(str(d))
    assert sorted(p.name for p in d.iterdir()) == ["sector_betas.parquet"]


def test_reset_missing_folder_is_fine(tmp_path):
    demo.reset(str(tmp_path / "data_demo"))
