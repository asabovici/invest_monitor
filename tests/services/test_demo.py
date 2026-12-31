"""Tests for the demo dataset: src/demo.py seed/reset and services.demo.

Everything runs in tmp_path; the real data_demo/ is never touched.
"""

import pandas as pd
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


def test_demo_underlyings_priced_under_the_lock(tmp_path):
    """M6: the demo's underlyings write waits for nobody: it refuses while an update holds the lock."""
    from src.data.underlyings import UnderlyingsBusy, underlyings_lock
    from src.database.database import Database

    db = Database(str(tmp_path / "d"))
    with underlyings_lock(db):
        with pytest.raises(UnderlyingsBusy):
            demo._price_demo_underlyings(db, pd.bdate_range("2026-01-01", periods=40))
    assert db.get_underlyings().empty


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


# ── Safety: a symlinked demo folder is never emptied ─────────────────────────


def _live_dir_with_data(tmp_path):
    live = tmp_path / "data"
    (live / "prices").mkdir(parents=True)
    (live / "portfolios.parquet").write_bytes(b"live")
    (live / "prices" / "AAPL.parquet").write_bytes(b"live")
    return live


def _listing(d):
    return sorted(str(p.relative_to(d)) for p in d.rglob("*"))


def test_reset_refuses_a_symlinked_demo_folder(tmp_path):
    live = _live_dir_with_data(tmp_path)
    before = _listing(live)
    (tmp_path / "data_demo").symlink_to(live, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        demo.reset(str(tmp_path / "data_demo"))
    assert _listing(live) == before


def test_reset_demo_refuses_a_symlinked_demo_folder(tmp_path):
    live = _live_dir_with_data(tmp_path)
    before = _listing(live)
    (tmp_path / "data_demo").symlink_to(live, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        reset_demo(str(tmp_path / "data_demo"))
    assert _listing(live) == before


def test_reset_demo_refuses_a_folder_inside_a_symlink_to_live(tmp_path):
    """A data_demo link one level down (another folder's data_demo pointing at
    the live data) is refused too."""
    live = _live_dir_with_data(tmp_path)
    before = _listing(live)
    alias = tmp_path / "alias"
    alias.mkdir()
    (alias / "data_demo").symlink_to(live, target_is_directory=True)
    with pytest.raises(ValueError):
        reset_demo(str(alias / "data_demo"))
    assert _listing(live) == before


def test_reset_removes_a_link_inside_without_following_it(tmp_path):
    live = _live_dir_with_data(tmp_path)
    before = _listing(live)
    d = tmp_path / "data_demo"
    d.mkdir()
    (d / "prices").symlink_to(live / "prices", target_is_directory=True)
    demo.reset(str(d))
    assert _listing(d) == []
    assert _listing(live) == before


# ── A seed whose metrics step failed is finished by the next seed ────────────


def test_seed_after_a_failed_metrics_step_adds_the_metrics(tmp_path, monkeypatch):
    from src.attribution import AttributionEngine

    d = str(tmp_path / "data_demo")

    def boom(self, *a, **k):
        raise RuntimeError("metrics failed")

    with monkeypatch.context() as m:
        m.setattr(AttributionEngine, "refresh_all", boom)
        with pytest.raises(RuntimeError):
            demo.seed(d)
    db = demo.seed(d)
    assert set(db.get_daily_portfolio_metrics()["portfolio_name"]) == set(demo.DEMO_PORTFOLIOS)


# ── demo fund holdings ───────────────────────────────────────────────────────

def test_seed_writes_demo_holdings(tmp_path):
    from datetime import date, timedelta

    from src.identifiers import normalise_isin

    db = demo.seed(str(tmp_path / "data_demo"), with_prices=False)
    expected = (date.today() - timedelta(days=60)).isoformat()
    stock_isins = {}
    for t in ("ACME", "BDRK", "CRST"):
        a = db.get_asset(t)
        assert normalise_isin(a.isin) == a.isin
        stock_isins[t] = a.isin

    for fund in ("DMND", "FRTS", "EMRD", "GRNT"):
        assert db.list_fund_holdings_dates(fund) == [expected]
        h = db.get_fund_holdings(fund)
        assert (h["source"] == "csv").all()
        assert abs(h["weight"].sum() - 1.0) <= 0.001

    for fund in ("DMND", "FRTS"):
        h = db.get_fund_holdings(fund).set_index("holding_ticker", drop=False)
        for t, isin in stock_isins.items():
            assert h.loc[t, "isin"] == isin
        outside = db.get_fund_holdings(fund)
        outside = outside[~outside["holding_ticker"].isin(stock_isins)]
        assert len(outside) == 2
        assert outside["holding_ticker"].isna().sum() == 1
        assert outside[outside["holding_ticker"].isna()]["isin"].notna().all()
        full = db.get_fund_holdings(fund)
        assert (full["asset_type"] == "Stock").all()
        assert (full["sector"].fillna("") != "").all()
        by_t = full.set_index("holding_ticker", drop=False)
        assert by_t.loc["ACME", "sector"] == "Technology"
        assert by_t.loc["BDRK", "sector"] == "Industrials"
        assert by_t.loc["CRST", "sector"] == "Healthcare"

    for fund in ("EMRD", "GRNT"):
        h = db.get_fund_holdings(fund)
        assert (h["asset_category"] == "DBT").all()
        assert h["maturity_date"].notna().all()
        assert h["coupon"].notna().all()
        assert (h["asset_type"] == "Bond").all()


# ── demo underlyings ─────────────────────────────────────────────────────────

from src.data.underlyings import coverage  # noqa: E402


def _underlying_state(d):
    from src.database import Database
    db = Database(d)
    cov = coverage(db)
    return cov, db.get_underlyings().set_index("key")


def test_seed_prices_demo_underlyings(tmp_path):
    d = str(tmp_path / "data_demo")
    demo.seed(d)
    cov, u = _underlying_state(d)
    assert cov["priced"] >= 4 and cov["total"] >= 5
    by_ticker = u.reset_index().set_index("ticker")
    for t in ("ACME", "BDRK", "CRST"):
        assert by_ticker.loc[t, "symbol_source"] == "direct"
    z = u.loc["TICKER:ZENO"]
    assert z["symbol_source"] == "manual" and z["price_status"] == "ok" and z["price_count"] >= 30
    nimbus = u[u["isin"].notna() & (u["symbol_source"] == "pending")]
    assert len(nimbus) == 1 and pd.isna(nimbus.iloc[0]["symbol"])


def test_reset_then_seed_gives_same_underlying_counts(tmp_path):
    d = str(tmp_path / "data_demo")
    demo.seed(d)
    first, _ = _underlying_state(d)
    reset_db_cache()
    demo.reset(d)
    demo.seed(d)
    assert _underlying_state(d)[0] == first
