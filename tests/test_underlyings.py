import pandas as pd
import pytest

from src.data.underlyings import MIN_PRICES, coverage, set_manual_symbol, sync_underlyings
from src.database.database import Database
from src.models import Asset, AssetType


def _h(rows):
    base = {"holding_ticker": None, "holding_name": "n", "weight": 0.1, "sector": "x", "asset_type": "Stock",
            "asset_category": "EC", "isin": None, "cusip": None, "country": None, "payoff": "Long",
            "is_derivative": False}
    return pd.DataFrame([{**base, **r} for r in rows])


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path))
    d.save_fund_holdings("F1", "2026-06-30", _h([
        {"isin": "US0378331005", "holding_ticker": "AAPL"},
        {"isin": "JP3633400001", "holding_ticker": "7203", "country": "JP"},
        {"holding_ticker": "ZZZ", "country": "JP"},
        {"isin": "US1111111111", "holding_ticker": "BND1", "asset_category": "DBT"},
        {"isin": "US2222222222", "holding_ticker": "DER", "is_derivative": True},
        {"isin": "US3333333333", "holding_ticker": "SHT", "payoff": "Short"},
    ]), source="edgar")
    d.save_fund_holdings("F2", "2026-06-30", _h([{"isin": "US0378331005", "holding_ticker": "AAPL"}]), source="edgar")
    return d


def _row(db, key):
    df = db.get_underlyings()
    return df[df["key"] == key].iloc[0]


def test_sync_rules(db):
    res = sync_underlyings(db)
    assert res == {"added": 3, "total": 3, "direct": 0}
    a = _row(db, "US0378331005")
    assert a["symbol"] == "AAPL" and a["symbol_source"] == "holding" and a["price_status"] == "pending"
    j = _row(db, "JP3633400001")
    assert j["symbol"] is None and j["symbol_source"] == "pending"
    assert _row(db, "TICKER:ZZZ")["symbol_source"] == "none"
    assert sync_underlyings(db)["added"] == 0
    keys = db.get_underlyings()["key"].tolist()
    assert keys.count("US0378331005") == 1
    for absent in ("US1111111111", "US2222222222", "US3333333333"):
        assert absent not in keys


def test_none_row_with_mapped_at_survives_sync(db):
    sync_underlyings(db)
    df = db.get_underlyings()
    df.loc[df["key"] == "TICKER:ZZZ", "mapped_at"] = "2026-12-01T00:00:00+00:00"
    db.save_underlyings(df)
    sync_underlyings(db)
    r = _row(db, "TICKER:ZZZ")
    assert r["symbol_source"] == "none" and r["mapped_at"] == "2026-12-01T00:00:00+00:00"


def test_fresh_store_price_read_and_direct_without_price_file(db):
    assert db.get_underlying_prices(["X"]).empty
    db.add_asset(Asset(ticker="BABA", name="Ali", asset_type=AssetType.STOCK, isin="US01609W1027"))
    db.save_fund_holdings("F3", "2026-06-30", _h([{"isin": "US01609W1027", "holding_ticker": "BABA"}]), source="edgar")
    sync_underlyings(db)
    r = _row(db, "US01609W1027")
    assert r["symbol_source"] == "direct" and r["price_count"] == 0


def test_direct_match_and_unmatch(db, tmp_path):
    db.add_asset(Asset(ticker="BABA", name="Ali", asset_type=AssetType.STOCK, isin="US01609W1027"))
    db.save_fund_holdings("F3", "2026-06-30", _h([{"isin": "US01609W1027", "holding_ticker": "BABA"}]), source="edgar")
    idx = pd.date_range("2026-01-01", periods=40)
    db.save_prices("BABA", pd.DataFrame({"Close": range(1, 41)}, index=idx))
    assert sync_underlyings(db)["direct"] == 1
    r = _row(db, "US01609W1027")
    assert r["symbol"] == "BABA" and r["symbol_source"] == "direct" and r["price_status"] == "direct"
    assert r["price_count"] == 40 and r["last_price_date"] == "2026-02-09"
    assert coverage(db)["priced"] == 1
    # coverage reads the live file: the stored count is stale after the file grows
    df = db.get_underlyings()
    df["price_count"] = 0
    db.save_underlyings(df)
    assert coverage(db)["priced"] == 1
    # un-match: the asset goes away, the row returns to the holding rule with prices cleared
    assets = db.get_all_assets()
    db.update_assets_direct(assets[assets["ticker"] != "BABA"])
    sync_underlyings(db)
    r = _row(db, "US01609W1027")
    assert r["symbol_source"] == "holding" and r["symbol"] == "BABA" and r["price_count"] == 0
    assert r["price_status"] == "pending"


def test_manual_survives_and_resets(db):
    sync_underlyings(db)
    r = set_manual_symbol(db, "JP3633400001", "7203.t")
    assert r["symbol"] == "7203.T" and r["symbol_source"] == "manual" and r["currency"] == "JPY"
    sync_underlyings(db)
    assert _row(db, "JP3633400001")["symbol_source"] == "manual"
    r = set_manual_symbol(db, "JP3633400001", None)
    assert r["symbol_source"] == "pending" and r["symbol"] is None
    r = set_manual_symbol(db, "US0378331005", "X")
    r = set_manual_symbol(db, "US0378331005", None)
    assert r["symbol_source"] == "holding" and r["symbol"] == "AAPL" and r["price_count"] == 0


def test_errors(db):
    sync_underlyings(db)
    with pytest.raises(ValueError, match="not found"):
        set_manual_symbol(db, "NOPE", "A")
    with pytest.raises(ValueError, match="Symbol must be 1"):
        set_manual_symbol(db, "JP3633400001", "ab cd")


def test_coverage(db):
    db.add_asset(Asset(ticker="C", name="C", asset_type=AssetType.STOCK))
    db.save_prices("C", pd.DataFrame({"Close": range(35)}, index=pd.date_range("2026-01-01", periods=35)))
    db.save_underlyings(pd.DataFrame([
        {"key": "a", "symbol": "A", "price_count": MIN_PRICES, "symbol_source": "holding"},
        {"key": "b", "symbol": None, "price_count": 0, "symbol_source": "pending"},
        {"key": "c", "symbol": "C", "price_count": MIN_PRICES + 5, "symbol_source": "direct"},
    ]))
    assert coverage(db) == {"total": 3, "mapped": 2, "priced": 2}
