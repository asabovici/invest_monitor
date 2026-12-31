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


def test_manual_survives_and_resets(db):
    sync_underlyings(db)
    r = set_manual_symbol(db, "JP3633400001", "7203.t")
    assert r["symbol"] == "7203.T" and r["symbol_source"] == "manual" and r["currency"] == "JPY"
    sync_underlyings(db)
    assert _row(db, "JP3633400001")["symbol_source"] == "manual"
    r = set_manual_symbol(db, "JP3633400001", None)
    assert r["symbol_source"] == "pending" and r["symbol"] is None


def test_errors(db):
    sync_underlyings(db)
    with pytest.raises(ValueError, match="not found"):
        set_manual_symbol(db, "NOPE", "A")
    with pytest.raises(ValueError, match="Symbol must be 1"):
        set_manual_symbol(db, "JP3633400001", "ab cd")


def test_coverage(db):
    db.save_underlyings(pd.DataFrame([
        {"key": "a", "symbol": "A", "price_count": MIN_PRICES, "symbol_source": "holding"},
        {"key": "b", "symbol": None, "price_count": 0, "symbol_source": "pending"},
        {"key": "c", "symbol": "C", "price_count": MIN_PRICES + 5, "symbol_source": "direct"},
    ]))
    assert coverage(db) == {"total": 3, "mapped": 2, "priced": 2}
