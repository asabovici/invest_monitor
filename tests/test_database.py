import os
import tempfile
import pandas as pd
import numpy as np
import pytest
from src.models import Asset, AssetType, Constituent, Position, Portfolio
from src.database.database import Database, FUND_HOLDINGS_COLUMNS


@pytest.fixture
def db(tmp_path):
    return Database(data_dir=str(tmp_path))


def make_asset(ticker="AAPL", asset_type=AssetType.STOCK, constituents=None):
    return Asset(
        ticker=ticker,
        name=f"{ticker} Inc",
        asset_type=asset_type,
        currency="USD",
        sector="Technology",
        constituents=constituents or [],
    )


def make_prices_df(ticker, dates, prices):
    idx = pd.to_datetime(dates)
    # yfinance returns a MultiIndex column in newer versions; simulate flat Close column
    df = pd.DataFrame({"Close": prices}, index=idx)
    df.index.name = "Date"
    return df


# --- Initialisation ---

def test_init_creates_empty_parquet_files(db, tmp_path):
    assert os.path.exists(os.path.join(str(tmp_path), "assets.parquet"))
    assert os.path.exists(os.path.join(str(tmp_path), "constituents.parquet"))
    assert os.path.isdir(os.path.join(str(tmp_path), "prices"))


def test_init_assets_has_correct_columns(db, tmp_path):
    df = pd.read_parquet(os.path.join(str(tmp_path), "assets.parquet"))
    assert list(df.columns) == [
        "ticker", "name", "asset_type", "currency", "sector",
        "income_rate", "payment_frequency", "cusip", "isin", "edgar_id",
    ]
    assert len(df) == 0


# --- add_asset ---

def test_add_asset_persists_row(db, tmp_path):
    db.add_asset(make_asset("AAPL"))
    df = pd.read_parquet(os.path.join(str(tmp_path), "assets.parquet"))
    assert len(df) == 1
    assert df.iloc[0]["ticker"] == "AAPL"
    assert df.iloc[0]["asset_type"] == "Stock"


def test_add_asset_upserts_on_duplicate(db, tmp_path):
    db.add_asset(make_asset("AAPL"))
    updated = Asset(ticker="AAPL", name="Apple Updated", asset_type=AssetType.STOCK, currency="USD")
    db.add_asset(updated)
    df = pd.read_parquet(os.path.join(str(tmp_path), "assets.parquet"))
    assert len(df) == 1
    assert df.iloc[0]["name"] == "Apple Updated"


def test_add_multiple_assets(db, tmp_path):
    db.add_asset(make_asset("AAPL"))
    db.add_asset(make_asset("MSFT"))
    df = pd.read_parquet(os.path.join(str(tmp_path), "assets.parquet"))
    assert len(df) == 2


def test_add_asset_with_constituents(db, tmp_path):
    constituents = [Constituent(ticker="AAPL", weight=0.07), Constituent(ticker="MSFT", weight=0.06)]
    db.add_asset(make_asset("SPY", AssetType.ETF, constituents=constituents))
    df = pd.read_parquet(os.path.join(str(tmp_path), "constituents.parquet"))
    assert len(df) == 2
    assert set(df["constituent_ticker"]) == {"AAPL", "MSFT"}


def test_add_asset_replaces_constituents_on_upsert(db, tmp_path):
    c1 = [Constituent(ticker="AAPL", weight=0.07)]
    db.add_asset(make_asset("SPY", AssetType.ETF, constituents=c1))
    c2 = [Constituent(ticker="MSFT", weight=0.05), Constituent(ticker="AMZN", weight=0.04)]
    db.add_asset(make_asset("SPY", AssetType.ETF, constituents=c2))
    df = pd.read_parquet(os.path.join(str(tmp_path), "constituents.parquet"))
    assert set(df["constituent_ticker"]) == {"MSFT", "AMZN"}


# --- get_all_tickers ---

def test_get_all_tickers_empty(db):
    assert db.get_all_tickers() == []


def test_get_all_tickers_returns_added_tickers(db):
    db.add_asset(make_asset("AAPL"))
    db.add_asset(make_asset("MSFT"))
    tickers = db.get_all_tickers()
    assert set(tickers) == {"AAPL", "MSFT"}


# --- save_prices ---

def test_save_prices_creates_file(db, tmp_path):
    df = make_prices_df("AAPL", ["2024-01-01", "2024-01-02"], [150.0, 152.0])
    db.save_prices("AAPL", df)
    assert os.path.exists(os.path.join(str(tmp_path), "prices", "AAPL.parquet"))


def test_save_prices_stores_correct_values(db, tmp_path):
    df = make_prices_df("AAPL", ["2024-01-01", "2024-01-02"], [150.0, 152.0])
    db.save_prices("AAPL", df)
    stored = pd.read_parquet(os.path.join(str(tmp_path), "prices", "AAPL.parquet"))
    assert len(stored) == 2
    assert stored.loc[pd.Timestamp("2024-01-01"), "price"] == 150.0


def test_save_prices_upserts_on_overlap(db, tmp_path):
    df1 = make_prices_df("AAPL", ["2024-01-01", "2024-01-02"], [150.0, 152.0])
    db.save_prices("AAPL", df1)
    # Same dates with different prices — new values should win
    df2 = make_prices_df("AAPL", ["2024-01-02", "2024-01-03"], [999.0, 155.0])
    db.save_prices("AAPL", df2)
    stored = pd.read_parquet(os.path.join(str(tmp_path), "prices", "AAPL.parquet"))
    assert len(stored) == 3
    assert stored.loc[pd.Timestamp("2024-01-02"), "price"] == 999.0


def test_save_prices_independent_per_ticker(db, tmp_path):
    df_aapl = make_prices_df("AAPL", ["2024-01-01"], [150.0])
    df_msft = make_prices_df("MSFT", ["2024-01-01"], [300.0])
    db.save_prices("AAPL", df_aapl)
    db.save_prices("MSFT", df_msft)
    assert os.path.exists(os.path.join(str(tmp_path), "prices", "AAPL.parquet"))
    assert os.path.exists(os.path.join(str(tmp_path), "prices", "MSFT.parquet"))


# --- get_historical_prices ---

def test_get_historical_prices_returns_pivot(db):
    db.save_prices("AAPL", make_prices_df("AAPL", ["2024-01-01", "2024-01-02"], [150.0, 152.0]))
    db.save_prices("MSFT", make_prices_df("MSFT", ["2024-01-01", "2024-01-02"], [300.0, 305.0]))
    result = db.get_historical_prices(["AAPL", "MSFT"])
    assert "AAPL" in result.columns
    assert "MSFT" in result.columns
    assert len(result) == 2


def test_get_historical_prices_filters_by_start_date(db):
    db.save_prices("AAPL", make_prices_df("AAPL", ["2024-01-01", "2024-01-02", "2024-01-03"], [150.0, 152.0, 154.0]))
    result = db.get_historical_prices(["AAPL"], start_date="2024-01-02")
    assert len(result) == 2


def test_get_historical_prices_missing_ticker_skipped(db):
    db.save_prices("AAPL", make_prices_df("AAPL", ["2024-01-01"], [150.0]))
    result = db.get_historical_prices(["AAPL", "NONEXISTENT"])
    assert "AAPL" in result.columns
    assert "NONEXISTENT" not in result.columns


def test_get_historical_prices_all_missing_returns_empty(db):
    result = db.get_historical_prices(["NONEXISTENT"])
    assert result.empty


# --- No sqlite3 references remain ---

def test_no_sqlite3_in_database_module():
    import ast
    src_path = os.path.join(os.path.dirname(__file__), "..", "src", "database", "database.py")
    with open(src_path) as f:
        source = f.read()
    assert "sqlite3" not in source


def test_no_sqlite3_in_collector_module():
    src_path = os.path.join(os.path.dirname(__file__), "..", "src", "collector.py")
    with open(src_path) as f:
        source = f.read()
    assert "sqlite3" not in source


# --- identifiers ---

def test_add_asset_without_identifiers_keeps_stored_ones(db):
    db.add_asset(Asset("AAPL", AssetType.STOCK, "Apple", cusip="037833100", isin="US0378331005"))
    db.add_asset(Asset("AAPL", AssetType.STOCK, "Apple"))
    a = db.get_asset("AAPL")
    assert (a.cusip, a.isin, a.edgar_id) == ("037833100", "US0378331005", None)


def test_update_assets_direct_keeps_identifier_columns_missing_from_frame(db):
    db.add_asset(Asset("VTI", AssetType.ETF, "Vanguard", cusip="922908769", isin="US9229087690", edgar_id="S000002848"))
    frame = db.get_all_assets().drop(columns=["cusip", "isin", "edgar_id"])
    frame.loc[0, "name"] = "Vanguard Total"
    db.update_assets_direct(frame)
    a = db.get_asset("VTI")
    assert a.name == "Vanguard Total"
    assert (a.cusip, a.isin, a.edgar_id) == ("922908769", "US9229087690", "S000002848")


def test_get_asset_reads_identifiers(db):
    db.add_asset(Asset("VTI", AssetType.ETF, "Vanguard", edgar_id="S000002848"))
    db.add_asset(Asset("AAPL", AssetType.STOCK, "Apple"))
    assert db.get_asset("VTI").edgar_id == "S000002848"
    assert db.get_asset("AAPL").isin is None
    df = db.get_all_assets().set_index("ticker")
    assert df.loc["AAPL", "isin"] is None


# ── Fund holdings source ──────────────────────────────────────────────────────

def _holdings(*tickers, weight=0.5):
    return pd.DataFrame({
        "holding_ticker": list(tickers),
        "holding_name": [t + " Inc" for t in tickers],
        "weight": [weight] * len(tickers),
        "sector": ["Technology"] * len(tickers),
        "asset_type": ["Stock"] * len(tickers),
    })


def test_fund_holdings_migration_marks_old_rows_csv(tmp_path):
    pd.DataFrame({
        "fund_ticker": ["VTI", "VTI"], "as_of_date": ["2026-05-13"] * 2,
        "holding_ticker": ["AAPL", "MSFT"], "holding_name": ["A", "M"],
        "weight": [0.5, 0.5], "sector": ["Tech", "Tech"], "asset_type": ["Stock"] * 2,
    }).to_parquet(tmp_path / "fund_holdings.parquet", index=False)
    d = Database(str(tmp_path))
    df = pd.read_parquet(tmp_path / "fund_holdings.parquet")
    assert (df["source"] == "csv").all()
    assert len(d.get_fund_holdings("VTI")) == 2


def test_get_fund_holdings_defaults_to_csv_only(db):
    db.save_fund_holdings("VTI", "2026-05-13", _holdings("AAPL"))
    db.save_fund_holdings("VTI", "2026-09-30", _holdings("MSFT"), source="edgar", filing_id="0001")
    assert db.get_fund_holdings("VTI")["holding_ticker"].tolist() == ["AAPL"]
    both = db.get_fund_holdings("VTI", sources=("csv", "edgar"))
    assert both["holding_ticker"].tolist() == ["MSFT"]
    assert db.list_fund_holdings_dates("VTI") == ["2026-05-13"]
    assert db.list_fund_holdings_dates("VTI", sources=("csv", "edgar")) == ["2026-09-30", "2026-05-13"]
    assert db.list_funds_with_holdings() == ["VTI"]


def test_save_same_date_other_source_keeps_both(db):
    db.save_fund_holdings("VTI", "2026-09-30", _holdings("AAPL"))
    db.save_fund_holdings("VTI", "2026-09-30", _holdings("MSFT"), source="edgar")
    db.save_fund_holdings("VTI", "2026-09-30", _holdings("NVDA"))  # replaces csv only
    assert db.get_fund_holdings("VTI", "2026-09-30")["holding_ticker"].tolist() == ["NVDA"]
    edgar = db.get_fund_holdings("VTI", "2026-09-30", sources=("edgar",))
    assert edgar["holding_ticker"].tolist() == ["MSFT"]


def test_delete_defaults_to_csv(db):
    db.save_fund_holdings("VTI", "2026-09-30", _holdings("AAPL"))
    db.save_fund_holdings("VTI", "2026-09-30", _holdings("MSFT"), source="edgar")
    db.delete_fund_holdings("VTI", "2026-09-30")
    assert db.get_fund_holdings("VTI", sources=("csv",)).empty
    assert len(db.get_fund_holdings("VTI", sources=("edgar",))) == 1


def test_list_fund_holdings_snapshots_counts_rows(db):
    db.save_fund_holdings("VTI", "2026-05-13", _holdings("AAPL", "MSFT"))
    db.save_fund_holdings("VTI", "2026-09-30", _holdings("AAPL"), source="edgar", filing_id="f1")
    snaps = db.list_fund_holdings_snapshots()
    assert list(snaps.columns) == ["fund_ticker", "as_of_date", "source", "filing_id", "holdings"]
    got = {(r.as_of_date, r.source): r.holdings for r in snaps.itertuples()}
    assert got == {("2026-05-13", "csv"): 2, ("2026-09-30", "edgar"): 1}
    assert snaps[snaps["source"] == "edgar"]["filing_id"].iloc[0] == "f1"


def test_fund_holdings_dtypes_roundtrip(db, tmp_path):
    db.save_fund_holdings("VTI", "2026-05-13", _holdings("AAPL"))
    full = _holdings("MSFT")
    full["value_usd"] = [10.0]
    full["coupon"] = [1.5]
    full["is_derivative"] = [False]
    db.save_fund_holdings("VTI", "2026-09-30", full, source="edgar")
    df = pd.read_parquet(tmp_path / "fund_holdings.parquet")
    assert len(df) == 2
    for c in ("weight", "value_usd", "coupon"):
        assert pd.api.types.is_float_dtype(df[c])
    assert list(df.columns) == FUND_HOLDINGS_COLUMNS


def test_record_holdings_refresh_upserts(db):
    assert db.get_holdings_refresh().empty
    db.record_holdings_refresh("VTI", "error", "boom")
    db.record_holdings_refresh("VTI", "ok", filing_id="f9")
    db.record_holdings_refresh("SPY", "not_found")
    r = db.get_holdings_refresh().set_index("fund_ticker")
    assert list(db.get_holdings_refresh().columns) == ["fund_ticker", "last_tried_at", "status", "message", "filing_id"]
    assert len(r) == 2
    assert r.loc["VTI", "status"] == "ok" and r.loc["VTI", "filing_id"] == "f9"
    assert r.loc["SPY", "status"] == "not_found"


def test_fund_holdings_and_refresh_writes_leave_no_temp_files(tmp_path):
    import os
    db = Database(data_dir=str(tmp_path))
    h = pd.DataFrame([{"holding_ticker": "AAPL", "holding_name": "Apple", "weight": 1.0, "sector": "", "asset_type": "EC"}])
    db.save_fund_holdings("VTI", "2026-09-30", h, source="edgar", filing_id="f")
    db.record_holdings_refresh("VTI", "ok")
    db.delete_fund_holdings("VTI", "2026-09-30", "edgar")
    db.record_holdings_refresh("VTI", "unchanged")
    assert db.get_fund_holdings("VTI", sources=("edgar",)).empty
    assert db.get_holdings_refresh().iloc[0]["status"] == "unchanged"
    assert not [f for f in os.listdir(tmp_path) if f.startswith(".tmp-")]


def test_atomic_parquet_write_keeps_default_file_mode(tmp_path):
    import os

    import pandas as pd

    from src.database.database import _write_parquet_atomic

    plain = tmp_path / "plain.parquet"
    pd.DataFrame({"a": [1]}).to_parquet(plain, index=False)
    atomic = tmp_path / "atomic.parquet"
    _write_parquet_atomic(pd.DataFrame({"a": [1]}), str(atomic))
    assert os.stat(atomic).st_mode & 0o777 == os.stat(plain).st_mode & 0o777


def test_underlying_files_created_with_columns(tmp_path):
    from src.database.database import UNDERLYING_COLUMNS, UNDERLYING_PRICE_COLUMNS
    Database(str(tmp_path))
    assert list(pd.read_parquet(tmp_path / "underlyings.parquet").columns) == UNDERLYING_COLUMNS
    assert list(pd.read_parquet(tmp_path / "underlying_prices.parquet").columns) == UNDERLYING_PRICE_COLUMNS


def test_upsert_underlying_prices_keeps_last(tmp_path):
    d = Database(str(tmp_path))
    d.upsert_underlying_prices(pd.DataFrame({"symbol": ["A", "A"], "date": ["2026-01-02"] * 2, "close": [1.0, 2.0]}))
    d.upsert_underlying_prices(pd.DataFrame({"symbol": ["A", "B"], "date": ["2026-01-02", "2026-01-02"], "close": [3.0, 9.0]}))
    wide = d.get_underlying_prices(["A"])
    assert list(wide.columns) == ["A"] and wide["A"].iloc[0] == 3.0 and wide.index.name == "date"
    stats = d.underlying_price_stats().set_index("symbol")
    assert stats.loc["A", "count"] == 1 and len(stats) == 2


def test_get_underlying_prices_reads_direct_ticker_file(tmp_path):
    d = Database(str(tmp_path))
    d.add_asset(Asset(ticker="BABA", name="Ali", asset_type=AssetType.STOCK))
    idx = pd.date_range("2026-01-01", periods=3)
    d.save_prices("BABA", pd.DataFrame({"Close": [1.0, 2.0, 3.0]}, index=idx))
    d.upsert_underlying_prices(pd.DataFrame({"symbol": ["X"], "date": ["2026-01-01"], "close": [5.0]}))
    wide = d.get_underlying_prices(["BABA", "X", "NOPE"])
    assert set(wide.columns) == {"BABA", "X"}
    assert len(wide["BABA"].dropna()) == 3


def test_save_underlyings_leaves_no_tmp_files(tmp_path):
    d = Database(str(tmp_path))
    d.save_underlyings(pd.DataFrame({"key": ["K"], "symbol": ["AAPL"], "extra": [1]}))
    got = d.get_underlyings()
    assert list(got.columns)[0] == "key" and "extra" not in got.columns and got["price_count"].iloc[0] == 0
    assert not [f for f in os.listdir(tmp_path) if f.startswith(".tmp-")]


def test_init_reads_only_the_schema_of_complete_files(tmp_path, monkeypatch):
    """M3: reopening a store with every column present never reads a whole table (underlying prices grow large)."""
    from src.database import database as dbmod

    d = dbmod.Database(str(tmp_path))
    d.upsert_underlying_prices(pd.DataFrame({"symbol": ["A"], "date": [pd.Timestamp("2026-01-02")], "close": [1.0]}))
    read = []
    real = pd.read_parquet
    monkeypatch.setattr(dbmod.pd, "read_parquet", lambda p, *a, **k: read.append(p) or real(p, *a, **k))
    dbmod.Database(str(tmp_path))
    assert read == []


def test_init_backfills_missing_column_atomically(tmp_path, monkeypatch):
    from src.database import database as dbmod

    dbmod.Database(str(tmp_path))
    path = tmp_path / "underlyings.parquet"
    pd.DataFrame({"key": ["k"]}).to_parquet(path, index=False)
    writes = []
    real = dbmod._write_parquet_atomic
    monkeypatch.setattr(dbmod, "_write_parquet_atomic", lambda df, p: writes.append(p) or real(df, p))
    d = dbmod.Database(str(tmp_path))
    assert str(path) in writes and list(d.get_underlyings()["key"]) == ["k"]
    assert "price_status" in pd.read_parquet(path).columns
