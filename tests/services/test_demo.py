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


# ── services.demo.reset_demo ─────────────────────────────────────────────────

from src.services import groups  # noqa: E402
from src.services.dashboard import get_snapshot  # noqa: E402
from src.services.demo import reset_demo  # noqa: E402
from src.services.income import get_income  # noqa: E402
from src.services.performance import get_performance  # noqa: E402
from src.services.reports import attribution  # noqa: E402
from src.services.risk import get_risk  # noqa: E402


def test_reset_demo_gives_every_screen_data(tmp_path):
    d = str(tmp_path / "data_demo")
    r = reset_demo(d)
    assert r.portfolios == sorted(demo.DEMO_PORTFOLIOS)
    assert r.metric_days > 200
    assert get_snapshot(d).holdings
    assert get_performance(d).dates
    assert attribution(d, "Demo Brokerage").dates
    get_risk(d)
    get_income(d)


def test_reset_demo_drops_added_data(tmp_path):
    d = str(tmp_path / "data_demo")
    reset_demo(d)
    groups.create_group(d, "Mine", "")
    reset_demo(d)
    assert groups.list_groups(d) == []


def test_reset_demo_reports_kept_files(tmp_path):
    import pandas as pd

    d = tmp_path / "data_demo"
    d.mkdir()
    betas = pd.DataFrame({"sector_a": ["Technology"], "sector_b": ["Energy"],
                          "beta": [0.4], "as_of_date": ["2026-12-01"]})
    betas.to_parquet(d / "sector_betas.parquet")
    r = reset_demo(str(d))
    assert r.kept == ["sector_betas.parquet"]
    assert pd.read_parquet(d / "sector_betas.parquet").equals(betas)


@pytest.mark.parametrize("bad", ["data", "data_demo/../data", "elsewhere"])
def test_reset_demo_refuses_other_folders(tmp_path, bad):
    with pytest.raises(ValueError, match="Only the demo dataset"):
        reset_demo(str(tmp_path / bad))


def test_reset_demo_serves_new_data_after_cached_read(tmp_path):
    d = str(tmp_path / "data_demo")
    reset_demo(d)
    groups.create_group(d, "Mine", "")
    assert groups.list_groups(d)  # warms _get_db for d
    reset_demo(d)
    assert groups.list_groups(d) == []
