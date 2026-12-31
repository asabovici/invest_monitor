import pandas as pd
import pytest

from src.data.edgar import NportSnapshot
from src.data.fund_holdings_refresh import (
    ambiguous_identifiers, backfill_identifiers, refresh_fund_holdings,
)
from src.database.database import Database
from src.models import Asset, AssetType, Portfolio, Position


def _holdings(rows):
    base = dict(holding_ticker=None, holding_name="x", weight=0.01, sector="", asset_type="EC",
                asset_category="EC", issuer_category="CORP", isin=None, cusip=None)
    return pd.DataFrame([{**base, **r} for r in rows])


def _snap(filing, rows, date="2026-09-30"):
    return NportSnapshot(as_of_date=date, filing_id=filing, series_id="S000000001", holdings=_holdings(rows))


class FakeClient:
    def __init__(self, snaps):
        self.snaps = snaps
        self.calls = []

    def fetch_latest(self, ticker, edgar_id=None):
        self.calls.append((ticker, edgar_id))
        if ticker == "VGIT":
            raise RuntimeError("SEC 504")
        if ticker == "BASMX":
            return None
        return self.snaps.get(ticker)


def _asset(t, typ=AssetType.ETF, **kw):
    return Asset(ticker=t, name=t, asset_type=typ, currency="USD", sector="", constituents=[], **kw)


def _db(tmp_path, assets, held):
    db = Database(data_dir=str(tmp_path))
    for a in assets:
        db.add_asset(a)
    db.save_portfolio(Portfolio(name="P", positions=[Position(asset=a, quantity=1, cost_basis=1) for a in assets if a.ticker in held]))
    return db


def test_refresh_stores_and_records(tmp_path):
    db = _db(tmp_path, [_asset("VTI"), _asset("VGIT"), _asset("BASMX", AssetType.FUND), _asset("AAPL", AssetType.STOCK)],
             {"VTI", "VGIT", "BASMX", "AAPL"})
    client = FakeClient({"VTI": _snap("f1", [{"holding_ticker": "AAPL", "weight": 0.5}])})
    res = refresh_fund_holdings(db, client)
    assert res["refreshed"] == ["VTI"]
    assert res["not_found"] == ["BASMX"]
    assert res["failed"] == ["VGIT: SEC 504"]
    status = db.get_holdings_refresh().set_index("fund_ticker")["status"].to_dict()
    assert status == {"VTI": "ok", "VGIT": "error", "BASMX": "not_found"}
    rows = db.get_fund_holdings("VTI", sources=("edgar",))
    assert len(rows) == 1 and rows.iloc[0]["source"] == "edgar" and rows.iloc[0]["filing_id"] == "f1"


def test_rerun_is_unchanged(tmp_path):
    db = _db(tmp_path, [_asset("VTI")], {"VTI"})
    client = FakeClient({"VTI": _snap("f1", [{"holding_ticker": "AAPL"}])})
    refresh_fund_holdings(db, client)
    n = len(db.get_fund_holdings("VTI", sources=("edgar",)))
    res = refresh_fund_holdings(db, client)
    assert res["unchanged"] == ["VTI"] and res["refreshed"] == []
    assert len(db.get_fund_holdings("VTI", sources=("edgar",))) == n
    assert db.get_holdings_refresh().iloc[0]["status"] == "unchanged"


def test_edgar_id_is_passed(tmp_path):
    db = _db(tmp_path, [_asset("BASMX", AssetType.FUND, edgar_id="S000012345")], {"BASMX"})
    client = FakeClient({})
    refresh_fund_holdings(db, client)
    assert client.calls == [("BASMX", "S000012345")]


def test_inner_fund_fetched_once(tmp_path):
    db = _db(tmp_path, [_asset("AAA"), _asset("BBB")], {"AAA"})
    client = FakeClient({
        "AAA": _snap("fa", [{"holding_ticker": "BBB", "weight": 0.10, "issuer_category": "RF"}]),
        "BBB": _snap("fb", [{"holding_ticker": "AAA", "weight": 0.10, "issuer_category": "RF"}]),
    })
    res = refresh_fund_holdings(db, client)
    assert res["refreshed"] == ["AAA"]
    assert [c[0] for c in client.calls].count("BBB") == 1
    assert [c[0] for c in client.calls].count("AAA") == 1
    assert not db.get_fund_holdings("BBB", sources=("edgar",)).empty
    assert "BBB" in res["inner"]["refreshed"]


def test_inner_skips_small_and_cash(tmp_path):
    db = _db(tmp_path, [_asset("AAA")], {"AAA"})
    client = FakeClient({"AAA": _snap("fa", [
        {"holding_ticker": "SMALL", "weight": 0.001, "issuer_category": "RF"},
        {"holding_ticker": "MMF", "weight": 0.2, "issuer_category": "RF", "asset_category": "STIV"},
    ])})
    refresh_fund_holdings(db, client)
    assert [c[0] for c in client.calls] == ["AAA"]


def _backfill_db(tmp_path, vti_isin="US0378331005", voo_isin="US0378331005", aapl_isin=None, other_isin=None):
    assets = [_asset("VTI"), _asset("VOO"), _asset("AAPL", AssetType.STOCK, isin=aapl_isin)]
    if other_isin:
        assets.append(_asset("APC", AssetType.STOCK, isin=other_isin))
    db = _db(tmp_path, assets, set())
    db.save_fund_holdings("VTI", "2026-09-30", _holdings([{"holding_ticker": "AAPL", "isin": vti_isin, "cusip": "037833100"}]), source="edgar", filing_id="a")
    db.save_fund_holdings("VOO", "2026-09-30", _holdings([{"holding_ticker": "AAPL", "isin": voo_isin}]), source="edgar", filing_id="b")
    return db


def test_backfill_fills_isin_and_cusip(tmp_path):
    db = _backfill_db(tmp_path)
    res = backfill_identifiers(db)
    assert res == {"filled": ["AAPL"], "ambiguous": {}}
    row = db.get_all_assets().set_index("ticker").loc["AAPL"]
    assert row["isin"] == "US0378331005" and row["cusip"] == "037833100"


def test_backfill_ambiguous(tmp_path):
    db = _backfill_db(tmp_path, voo_isin="US0378331112")
    expected = {"AAPL": ["US0378331005", "US0378331112"]}
    assert ambiguous_identifiers(db) == expected
    res = backfill_identifiers(db)
    assert res["filled"] == [] and res["ambiguous"] == expected
    assert db.get_all_assets().set_index("ticker").loc["AAPL"]["isin"] is None


def test_backfill_never_overwrites(tmp_path):
    db = _backfill_db(tmp_path, aapl_isin="US0000000000")
    assert backfill_identifiers(db)["filled"] == []
    assert db.get_all_assets().set_index("ticker").loc["AAPL"]["isin"] == "US0000000000"


def test_backfill_skips_isin_on_other_asset(tmp_path):
    db = _backfill_db(tmp_path, other_isin="US0378331005")
    res = backfill_identifiers(db)
    assert res["filled"] == []
    assert res["ambiguous"] == {"AAPL": ["US0378331005"]}


def test_save_failure_is_recorded_and_others_continue(tmp_path, monkeypatch):
    db = _db(tmp_path, [_asset("AAA"), _asset("BBB"), _asset("AAPL", AssetType.STOCK)], {"AAA", "BBB"})
    client = FakeClient({
        "AAA": _snap("fa", [{"holding_ticker": "AAPL", "isin": "US0378331005"}]),
        "BBB": _snap("fb", [{"holding_ticker": "AAPL", "isin": "US0378331005"}]),
    })
    real = db.save_fund_holdings

    def flaky(fund, *a, **k):
        if fund == "AAA":
            raise OSError("disk full")
        return real(fund, *a, **k)

    monkeypatch.setattr(db, "save_fund_holdings", flaky)
    res = refresh_fund_holdings(db, client)
    assert res["failed"] == ["AAA: disk full"]
    assert res["refreshed"] == ["BBB"]
    status = db.get_holdings_refresh().set_index("fund_ticker")["status"].to_dict()
    assert status == {"AAA": "error", "BBB": "ok"}
    assert res["backfill"]["filled"] == ["AAPL"]


def _hold_lock(tmp_path):
    import fcntl, os
    fd = os.open(os.path.join(str(tmp_path), ".fund_holdings_refresh.lock"), os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def test_refresh_refused_while_lock_held(tmp_path):
    import os
    db = _db(tmp_path, [_asset("VTI")], {"VTI"})
    fd = _hold_lock(tmp_path)
    try:
        client = FakeClient({"VTI": _snap("f1", [{"holding_ticker": "AAPL"}])})
        with pytest.raises(ValueError, match="already running"):
            refresh_fund_holdings(db, client)
        assert client.calls == [] and db.get_holdings_refresh().empty
    finally:
        os.close(fd)
    assert refresh_fund_holdings(db, client)["refreshed"] == ["VTI"]  # released afterwards
