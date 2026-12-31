"""Service layer for /fund-holdings: list, refresh, CSV upload, holdings page, delete."""

import datetime as dt

import pandas as pd
import pytest

from src.data.edgar import NportSnapshot
from src.models import Asset, AssetType, Portfolio, Position
from src.services import fund_holdings as svc
from src.services._db import _get_db
from src.services.schemas.fund_holdings import UploadHoldingsRequest

ISHARES = (
    "iShares Core S&P 500 ETF\n\n"
    "Ticker,Name,Sector,Asset Class,Weight (%)\n"
    "AAPL,APPLE INC,Information Technology,Equity,60\n"
    "MSFT,MICROSOFT CORP,Information Technology,Equity,40\n"
)


class FakeClient:
    def __init__(self, snaps=None):
        self.snaps = snaps or {}
        self.calls = []

    def fetch_latest(self, ticker, edgar_id=None):
        self.calls.append(ticker)
        return self.snaps.get(ticker)


def _rows(rows):
    base = dict(holding_ticker=None, holding_name="x", weight=0.01, sector="", asset_type="EC",
                asset_category="EC", issuer_category="CORP", isin=None, cusip=None)
    return pd.DataFrame([{**base, **r} for r in rows])


def _snap(filing, rows, date="2026-09-30"):
    return NportSnapshot(as_of_date=date, filing_id=filing, series_id="S1", holdings=_rows(rows))


@pytest.fixture
def d(tmp_path):
    db = _get_db(str(tmp_path))
    vti = Asset(ticker="VTI", name="Vanguard Total", asset_type=AssetType.ETF)
    voo = Asset(ticker="VOO", name="Vanguard 500", asset_type=AssetType.ETF)
    aapl = Asset(ticker="AAPL", name="Apple", asset_type=AssetType.STOCK)
    for a in (vti, voo, aapl):
        db.add_asset(a)
    db.save_portfolio(Portfolio(name="P", positions=[Position(asset=vti, quantity=1, cost_basis=1),
                                                     Position(asset=aapl, quantity=1, cost_basis=1)]))
    return str(tmp_path)


def test_list_funds_held_without_snapshot(d):
    res = svc.list_funds(d)
    assert [f.ticker for f in res.funds] == ["VTI"]
    assert res.funds[0].in_use is None and res.funds[0].snapshots == []
    assert res.ambiguous == []


def test_identity_set_follows_env(d, monkeypatch):
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    assert svc.list_funds(d).identity_set is False
    monkeypatch.setenv("EDGAR_IDENTITY", "Test Client test@example.com")
    assert svc.list_funds(d).identity_set is True


def test_list_funds_includes_unheld_fund_with_snapshot(d):
    _get_db(d).save_fund_holdings("VOO", "2026-09-30", _rows([{"holding_ticker": "AAPL"}]), source="edgar", filing_id="f")
    assert [f.ticker for f in svc.list_funds(d).funds] == ["VOO", "VTI"]


def test_in_use_prefers_newer_csv_then_csv_on_tie(d):
    db = _get_db(d)
    db.save_fund_holdings("VTI", "2026-06-30", _rows([{"holding_ticker": "AAPL"}]), source="csv")
    db.save_fund_holdings("VTI", "2026-03-31", _rows([{"holding_ticker": "AAPL"}]), source="edgar", filing_id="old")
    f = svc.list_funds(d).funds[0]
    assert (f.in_use.source, f.in_use.as_of_date) == ("csv", "2026-06-30")
    db.save_fund_holdings("VTI", "2026-06-30", _rows([{"holding_ticker": "AAPL"}, {"holding_ticker": "MSFT"}]),
                          source="edgar", filing_id="tie")
    f = svc.list_funds(d).funds[0]
    assert f.in_use.source == "csv"
    assert [(s.as_of_date, s.source) for s in f.snapshots] == [
        ("2026-06-30", "csv"), ("2026-06-30", "edgar"), ("2026-03-31", "edgar")]
    db.save_fund_holdings("VTI", "2026-09-30", _rows([{"holding_ticker": "AAPL"}]), source="edgar", filing_id="new")
    assert svc.list_funds(d).funds[0].in_use.source == "edgar"


def test_list_funds_carries_last_refresh(d):
    _get_db(d).record_holdings_refresh("VTI", "error", "SEC 504")
    f = svc.list_funds(d).funds[0]
    assert f.last_status == "error" and f.last_message == "SEC 504" and f.last_tried_at


def test_refresh_result(d):
    client = FakeClient({"VTI": _snap("f1", [{"holding_ticker": "AAPL", "isin": "US0378331005"}])})
    res = svc.refresh(d, client=client)
    assert res.refreshed == ["VTI"] and res.failed == [] and res.not_found == []
    assert res.filled_identifiers == ["AAPL"]
    assert svc.refresh(d, client=client).unchanged == ["VTI"]


def test_refresh_named_tickers_and_validation(d):
    client = FakeClient()
    assert svc.refresh(d, ["voo"], client=client).not_found == ["VOO"]
    with pytest.raises(ValueError, match="is not an ETF or Fund"):
        svc.refresh(d, ["AAPL"], client=client)
    with pytest.raises(ValueError, match="not found"):
        svc.refresh(d, ["NOPE"], client=client)


def test_refresh_without_identity_raises_and_writes_nothing(d, monkeypatch):
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    with pytest.raises(ValueError, match="EDGAR_IDENTITY is not set"):
        svc.refresh(d)
    assert _get_db(d).get_holdings_refresh().empty


def test_upload_csv_saves_csv_snapshot(d):
    st = svc.upload_csv(d, "VTI", UploadHoldingsRequest(as_of_date=dt.date(2026, 9, 30), csv_text=ISHARES))
    assert st.in_use.source == "csv" and st.in_use.holdings == 2 and st.in_use.as_of_date == "2026-09-30"
    assert len(_get_db(d).get_fund_holdings("VTI")) == 2


def test_upload_future_date_refused(d):
    with pytest.raises(ValueError):
        UploadHoldingsRequest(as_of_date=dt.date.today() + dt.timedelta(days=1), csv_text=ISHARES)


def test_upload_bad_csv_is_value_error_and_unknown_ticker(d):
    with pytest.raises(ValueError, match="weight column"):
        svc.upload_csv(d, "VTI", UploadHoldingsRequest(as_of_date=dt.date(2026, 9, 30), csv_text="a,b,c\nx,y,z\n"))
    with pytest.raises(ValueError, match="not found"):
        svc.upload_csv(d, "NOPE", UploadHoldingsRequest(as_of_date=dt.date(2026, 9, 30), csv_text=ISHARES))


def _seed_many(d):
    rows = [{"holding_ticker": f"T{i}", "holding_name": f"Name {i}", "weight": i / 1000} for i in range(1, 6)]
    rows.append({"holding_ticker": "AAPL", "holding_name": "Apple Inc", "weight": 0.5, "isin": "US0378331005"})
    _get_db(d).save_fund_holdings("VTI", "2026-09-30", _rows(rows), source="edgar", filing_id="f")


def test_page_slices_and_sorts_by_weight(d):
    _seed_many(d)
    p = svc.get_holdings_page(d, "VTI", offset=1, limit=2)
    assert (p.total, p.offset, p.source, p.as_of_date) == (6, 1, "edgar", "2026-09-30")
    assert [r.holding_ticker for r in p.rows] == ["T5", "T4"]


def test_page_search_case_insensitive(d):
    _seed_many(d)
    assert [r.holding_ticker for r in svc.get_holdings_page(d, "VTI", q="appl").rows] == ["AAPL"]
    assert svc.get_holdings_page(d, "VTI", q="us03783").total == 1
    assert svc.get_holdings_page(d, "VTI", q="t3").total == 1


def test_page_picks_requested_snapshot_and_missing_raises(d):
    _seed_many(d)
    _get_db(d).save_fund_holdings("VTI", "2026-09-30", _rows([{"holding_ticker": "ZZZ"}]), source="csv")
    assert svc.get_holdings_page(d, "VTI").source == "csv"
    assert svc.get_holdings_page(d, "VTI", source="edgar").total == 6
    with pytest.raises(ValueError, match="Holdings for VOO do not exist."):
        svc.get_holdings_page(d, "VOO")


def test_delete_snapshot(d):
    _seed_many(d)
    svc.delete_snapshot(d, "VTI", "2026-09-30", "edgar")
    assert svc.list_funds(d).funds[0].snapshots == []
    with pytest.raises(ValueError, match="does not exist"):
        svc.delete_snapshot(d, "VTI", "2026-09-30", "edgar")


def test_refresh_dedupes_case_variants(d):
    client = FakeClient()
    res = svc.refresh(d, ["voo", "VOO"], client=client)
    assert client.calls == ["VOO"] and res.not_found == ["VOO"]


def test_holdings_page_rejects_negative_offset(tmp_path) -> None:
    with pytest.raises(ValueError, match="offset"):
        svc.get_holdings_page(str(tmp_path), "VTI", offset=-1)
