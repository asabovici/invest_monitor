import pandas as pd
import pytest

import fcntl
import os

from src.data.openfigi import RateLimited
from src.data.underlyings import (
    MIN_PRICES, coverage, map_symbols, set_manual_symbol, sync_underlyings, underlyings_lock,
)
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


TOYOTA = {"figi": "F1", "compositeFIGI": "F1", "ticker": "7203", "exchCode": "JP", "marketSector": "Equity"}
TENCENT = {"figi": "F2", "compositeFIGI": "F2", "ticker": "700", "exchCode": "HK", "marketSector": "Equity"}
NOW = "2026-12-31T00:00:00+00:00"


class FakeFigi:
    def __init__(self, batch_size=10, fail_on=None, exc=RateLimited):
        self.batch_size, self.calls, self.fail_on, self.exc = batch_size, [], fail_on, exc
        self.by_isin = {"JP3633400001": {"data": [TOYOTA]}, "KYG875721634": {"data": [TENCENT]},
                        "JP0000000002": {"warning": "No identifier found."}}

    def map(self, jobs):
        self.calls.append(jobs)
        if self.fail_on == len(self.calls):
            raise self.exc()
        return [self.by_isin.get(j["idValue"], {"warning": "No identifier found."}) for j in jobs]


@pytest.fixture
def mdb(tmp_path):
    d = Database(str(tmp_path))
    d.save_fund_holdings("F1", "2026-06-30", _h([
        {"isin": "JP3633400001", "holding_ticker": "7203", "country": "JP", "currency": "JPY"},
        {"isin": "KYG875721634", "holding_ticker": "700", "country": "KY", "currency": "HKD"},
        {"isin": "JP0000000002", "holding_ticker": "9999", "country": "JP"},
    ]), source="edgar")
    sync_underlyings(d)
    return d


def test_map_symbols(mdb):
    fig = FakeFigi()
    res = map_symbols(mdb, fig, NOW)
    assert res == {"mapped": 2, "unmapped": 1, "remaining": 0, "rate_limited": False, "error": None}
    t = _row(mdb, "JP3633400001")
    assert (t["symbol"], t["currency"], t["symbol_source"], t["exch_code"]) == ("7203.T", "JPY", "openfigi", "JP")
    assert t["price_status"] == "pending"
    assert _row(mdb, "KYG875721634")["symbol"] == "0700.HK"
    w = _row(mdb, "JP0000000002")
    assert w["symbol_source"] == "none" and w["price_status"] == "none" and w["mapped_at"] == NOW
    assert fig.calls[0][0] == {"idType": "ID_ISIN", "idValue": "JP0000000002"}  # sorted by key


def test_rate_limit_then_resume(mdb):
    fig = FakeFigi(batch_size=1, fail_on=2)
    res = map_symbols(mdb, fig, NOW)
    assert res["rate_limited"] is True and res["remaining"] == 2 and res["mapped"] + res["unmapped"] == 1
    df = mdb.get_underlyings().set_index("key")
    assert df.at["JP0000000002", "mapped_at"] == NOW and df.at["JP0000000002", "symbol_source"] == "none"
    for k in ("JP3633400001", "KYG875721634"):
        assert df.at[k, "symbol_source"] == "pending" and pd.isna(df.at[k, "mapped_at"])
    res = map_symbols(mdb, FakeFigi(batch_size=1), NOW)
    assert res["remaining"] == 0 and not (mdb.get_underlyings()["symbol_source"] == "pending").any()


def test_crash_keeps_first_key(mdb):
    fig = FakeFigi(batch_size=1, fail_on=2, exc=KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        map_symbols(mdb, fig, NOW)
    df = mdb.get_underlyings()
    assert (df["symbol_source"] != "pending").sum() == 1
    assert len(df) == 3


def test_retry_window(mdb):
    map_symbols(mdb, FakeFigi(), NOW)
    df = mdb.get_underlyings()
    df.loc[df["key"] == "JP0000000002", "mapped_at"] = "2026-12-28T00:00:00+00:00"
    mdb.save_underlyings(df)
    assert map_symbols(mdb, FakeFigi(), NOW) == {"mapped": 0, "unmapped": 0, "remaining": 0, "rate_limited": False, "error": None}
    df.loc[df["key"] == "JP0000000002", "mapped_at"] = "2026-12-23T00:00:00+00:00"
    mdb.save_underlyings(df)
    fig = FakeFigi()
    assert map_symbols(mdb, fig, NOW)["unmapped"] == 1
    assert _row(mdb, "JP0000000002")["mapped_at"] == NOW


def test_manual_rows_skipped(mdb):
    set_manual_symbol(mdb, "JP3633400001", "TM")
    fig = FakeFigi()
    map_symbols(mdb, fig, NOW)
    sent = [j["idValue"] for c in fig.calls for j in c]
    assert "JP3633400001" not in sent
    assert _row(mdb, "JP3633400001")["symbol"] == "TM"


def test_lock(mdb):
    fd = os.open(os.path.join(mdb.data_dir, ".underlyings.lock"), os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        with pytest.raises(ValueError, match="already being updated"):
            with underlyings_lock(mdb):
                pass
    finally:
        os.close(fd)
    with underlyings_lock(mdb):
        pass


def test_two_chunks(mdb):
    fig = FakeFigi(batch_size=2)
    res = map_symbols(mdb, fig, NOW)
    assert len(fig.calls) == 2 and [len(c) for c in fig.calls] == [2, 1]
    assert res == {"mapped": 2, "unmapped": 1, "remaining": 0, "rate_limited": False, "error": None}


def test_cusip_job(tmp_path):
    d = Database(str(tmp_path))
    d.save_fund_holdings("F1", "2026-06-30", _h([{"cusip": "123456789", "holding_ticker": "XX", "country": "JP"}]),
                         source="edgar")
    sync_underlyings(d)
    fig = FakeFigi()
    map_symbols(d, fig, NOW)
    assert fig.calls[0] == [{"idType": "ID_CUSIP", "idValue": "123456789"}]


def test_deadline_passed_sends_nothing(mdb):
    fig = FakeFigi()
    res = map_symbols(mdb, fig, NOW, deadline=0.0)
    assert fig.calls == [] and res["remaining"] == 3 and res["mapped"] == 0


def test_runtime_error_stops_with_error(mdb):
    fig = FakeFigi(batch_size=1, fail_on=2, exc=lambda: RuntimeError("boom"))
    res = map_symbols(mdb, fig, NOW)
    assert res["error"] == "boom" and res["rate_limited"] is False and res["remaining"] == 2
    df = mdb.get_underlyings()
    assert (df["symbol_source"] == "pending").sum() == 2 and df["mapped_at"].notna().sum() == 1


def test_unparseable_mapped_at_is_stale(mdb):
    map_symbols(mdb, FakeFigi(), NOW)
    df = mdb.get_underlyings()
    df.loc[df["key"] == "JP0000000002", "mapped_at"] = "garbage"
    mdb.save_underlyings(df)
    assert map_symbols(mdb, FakeFigi(), NOW)["unmapped"] == 1


def test_sync_accepts_equity_asset_type_without_category(tmp_path):
    from src.data.underlyings import sync_underlyings
    from src.database.database import Database
    db = Database(str(tmp_path))
    df = pd.DataFrame([{"holding_ticker": "AAPL", "holding_name": "Apple", "weight": 1.0, "sector": "",
                        "asset_type": "Equity", "asset_category": None, "issuer_category": None,
                        "isin": None, "cusip": None}])
    db.save_fund_holdings("VTI", "2026-09-30", df, source="csv")
    sync_underlyings(db)
    assert list(db.get_underlyings()["key"]) == ["TICKER:AAPL"]


def test_openfigi_direct_row_does_not_flip(tmp_path):
    """F1: a non-US ISIN mapped by OpenFIGI to a held ticker (asset without ISIN) stays direct across syncs."""
    d = Database(str(tmp_path))
    d.add_asset(Asset(ticker="BABA", name="Ali", asset_type=AssetType.STOCK))
    d.save_prices("BABA", pd.DataFrame({"Close": range(1, 41)}, index=pd.date_range("2026-01-01", periods=40)))
    d.save_fund_holdings("F1", "2026-06-30", _h([
        {"isin": "KYG017191142", "holding_ticker": "9988", "country": "CN", "currency": "HKD"},
    ]), source="edgar")
    sync_underlyings(d)
    df = d.get_underlyings()
    df.loc[0, ["symbol", "symbol_source", "currency", "exch_code"]] = ["BABA", "openfigi", "USD", "US"]
    d.save_underlyings(df)
    for _ in range(2):
        assert sync_underlyings(d)["direct"] == 1
        r = _row(d, "KYG017191142")
        assert (r["symbol"], r["symbol_source"], r["price_status"], r["price_count"]) == ("BABA", "direct", "direct", 40)
        fig = FakeFigi()
        assert map_symbols(d, fig, NOW)["remaining"] == 0 and fig.calls == []


def test_direct_row_rematches_by_isin_after_symbol_change(db):
    db.add_asset(Asset(ticker="BABA", name="Ali", asset_type=AssetType.STOCK, isin="US01609W1027"))
    db.save_fund_holdings("F3", "2026-06-30", _h([{"isin": "US01609W1027", "holding_ticker": "BABA"}]), source="edgar")
    sync_underlyings(db)
    assert _row(db, "US01609W1027")["symbol_source"] == "direct"
    # the ISIN still matches, so the row stays direct with the asset's ticker
    df = db.get_underlyings()
    df.loc[df["key"] == "US01609W1027", "symbol"] = "OLD"
    db.save_underlyings(df)
    sync_underlyings(db)
    assert _row(db, "US01609W1027")["symbol"] == "BABA"


def test_manual_symbol_equal_to_held_ticker_reads_live_file(db):
    """F2: priced_keys/coverage read the live prices/<T> file for a manual symbol that is a held ticker."""
    from src.data.underlyings import priced_keys
    db.add_asset(Asset(ticker="TM", name="Toyota ADR", asset_type=AssetType.STOCK))
    db.save_prices("TM", pd.DataFrame({"Close": range(1, 41)}, index=pd.date_range("2026-01-01", periods=40)))
    db.add_asset(Asset(ticker="USDX", name="cash", asset_type=AssetType.CASH))
    db.save_prices("USDX", pd.DataFrame({"Close": [1.0] * 40}, index=pd.date_range("2026-01-01", periods=40)))
    sync_underlyings(db)
    set_manual_symbol(db, "JP3633400001", "TM")
    set_manual_symbol(db, "TICKER:ZZZ", "USDX")  # a cash ticker is never read as a price file
    assert _row(db, "JP3633400001")["price_count"] == 0
    assert priced_keys(db) == {"JP3633400001"}
    assert coverage(db)["priced"] == 1


def _fund(d, ticker, qty, cost, close=None):
    from src.models import Portfolio, Position
    a = Asset(ticker=ticker, name=ticker, asset_type=AssetType.ETF)
    d.add_asset(a)
    if close is not None:
        d.save_prices(ticker, pd.DataFrame({"Close": [close / 2, close]}, index=pd.date_range("2026-06-01", periods=2)))
    return Position(asset=a, quantity=qty, cost_basis=cost)


def test_key_exposure(tmp_path):
    from src.data.underlyings import key_exposure
    from src.models import Portfolio
    d = Database(str(tmp_path))
    # F1: 10 × last close 50 = 500. Its in-use snapshot is the CSV one (newest date, CSV before EDGAR on a tie).
    d.save_fund_holdings("F1", "2026-03-31", _h([{"isin": "US000000000A", "weight": 1.0}]), source="edgar")
    d.save_fund_holdings("F1", "2026-06-30", _h([{"isin": "US000000000B", "weight": 0.9}]), source="edgar")
    d.save_fund_holdings("F1", "2026-06-30", _h([
        {"isin": "US000000000A", "weight": 0.6}, {"isin": "US000000000B", "weight": 0.3},
        {"isin": "US000000000C", "weight": -0.1},
    ]), source="csv")
    # F2: no price file, 5 × cost 20 = 100
    d.save_fund_holdings("F2", "2026-06-30", _h([{"isin": "US000000000A", "weight": 2.0}]), source="edgar")
    # F3 has a snapshot but is not held
    d.save_fund_holdings("F3", "2026-06-30", _h([{"isin": "US000000000D", "weight": 1.0}]), source="edgar")
    d.save_portfolio(Portfolio(name="P", positions=[_fund(d, "F1", 10, 1.0, close=50.0), _fund(d, "F2", 5, 20.0)]))
    exp = key_exposure(d)
    assert exp["US000000000A"] == pytest.approx(500 * 0.6 / 0.9 + 100)
    assert exp["US000000000B"] == pytest.approx(500 * 0.3 / 0.9)
    assert "US000000000C" not in exp and "US000000000D" not in exp


def test_key_exposure_without_fund_values_uses_weights(tmp_path):
    from src.data.underlyings import key_exposure
    d = Database(str(tmp_path))
    d.save_fund_holdings("F1", "2026-06-30", _h([{"isin": "US000000000A", "weight": 0.75},
                                                 {"isin": "US000000000B", "weight": 0.25}]), source="edgar")
    d.save_fund_holdings("F2", "2026-06-30", _h([{"isin": "US000000000A", "weight": 0.5}]), source="edgar")
    assert key_exposure(d) == pytest.approx({"US000000000A": 1.75, "US000000000B": 0.25})


def test_map_symbols_orders_by_exposure(tmp_path):
    d = Database(str(tmp_path))
    d.save_fund_holdings("F1", "2026-06-30", _h([
        {"isin": "JP0000000002", "holding_ticker": "9999", "country": "JP", "weight": 0.1},
        {"isin": "KYG875721634", "holding_ticker": "700", "country": "KY", "currency": "HKD", "weight": 0.2},
        {"isin": "JP3633400001", "holding_ticker": "7203", "country": "JP", "currency": "JPY", "weight": 0.5},
    ]), source="edgar")
    sync_underlyings(d)
    fig = FakeFigi(batch_size=1)
    map_symbols(d, fig, NOW)
    assert [c[0]["idValue"] for c in fig.calls] == ["JP3633400001", "KYG875721634", "JP0000000002"]


def test_update_gives_mapping_half_the_budget_when_prices_wait(mdb, monkeypatch):
    import time as _time
    import src.data.underlyings as und
    seen = {}

    def fake_map(db, client, now, deadline=None):
        seen["map"] = deadline
        return {"mapped": 0, "unmapped": 0, "remaining": 0, "rate_limited": False, "error": None}

    def fake_prices(db, source, today, deadline=None, sleep=None):
        seen["prices"] = deadline
        return {}

    monkeypatch.setattr(und, "map_symbols", fake_map)
    monkeypatch.setattr("src.data.underlying_prices.collect_underlying_prices", fake_prices)
    df = mdb.get_underlyings()
    df.loc[df["key"] == "JP3633400001", ["symbol", "symbol_source", "price_status"]] = ["7203.T", "manual", "pending"]
    mdb.save_underlyings(df)
    t0 = _time.monotonic()
    und.update_underlyings(mdb, None, None, minutes=10)
    assert seen["prices"] - seen["map"] == pytest.approx(300, abs=1)
    assert seen["prices"] == pytest.approx(t0 + 600, abs=1)
    # nothing waiting for prices: mapping may use the whole budget
    df.loc[df["key"] == "JP3633400001", "prices_tried_at"] = _time.strftime("%Y-%m-%d")
    mdb.save_underlyings(df)
    seen.clear()
    und.update_underlyings(mdb, None, None, minutes=10)
    assert seen["prices"] == pytest.approx(seen["map"], abs=0.01)
