"""HTTP contract of /fund-holdings."""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.api import rate_limit as rl
from src.api.main import app
from src.data.edgar import NportSnapshot
from src.models import Asset, AssetType, Portfolio, Position
from src.services._db import _get_db

CSV = ("Ticker,Name,Sector,Asset Class,Weight (%)\n"
       "AAPL,APPLE INC,Information Technology,Equity,60\nMSFT,MICROSOFT CORP,Information Technology,Equity,40\n")


class FakeClient:
    calls = 0

    def fetch_latest(self, ticker, edgar_id=None):
        FakeClient.calls += 1
        h = pd.DataFrame([{"holding_ticker": "AAPL", "holding_name": "Apple", "weight": 1.0, "sector": "",
                           "asset_type": "EC", "asset_category": "EC", "issuer_category": "CORP",
                           "isin": None, "cusip": None}])
        return NportSnapshot(as_of_date="2026-09-30", filing_id="f1", series_id="S1", holdings=h)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def headers(tmp_path):
    db = _get_db(str(tmp_path))
    vti = Asset(ticker="VTI", name="Vanguard Total", asset_type=AssetType.ETF)
    db.add_asset(vti)
    db.save_portfolio(Portfolio(name="P", positions=[Position(asset=vti, quantity=1, cost_basis=1)]))
    return {"X-Data-Dir": str(tmp_path)}


def test_list_shape(client, headers):
    r = client.get("/fund-holdings", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"funds", "ambiguous", "identity_set", "underlyings"}
    assert body["funds"][0]["ticker"] == "VTI" and body["funds"][0]["in_use"] is None


def test_refresh_requires_a_body(client, headers):
    assert client.post("/fund-holdings/refresh", headers=headers).status_code == 422


def test_refresh_calls_service(client, headers, monkeypatch):
    monkeypatch.setenv("EDGAR_IDENTITY", "Test Client test@example.com")
    monkeypatch.setattr("src.services.fund_holdings.EdgarClient", FakeClient)
    r = client.post("/fund-holdings/refresh", json={}, headers=headers)
    assert r.status_code == 200
    assert r.json() == {"refreshed": ["VTI"], "unchanged": [], "not_found": [], "failed": [],
                        "filled_identifiers": []}


def test_refresh_without_identity_is_400(client, headers, monkeypatch):
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    r = client.post("/fund-holdings/refresh", json={}, headers=headers)
    assert r.status_code == 400 and "EDGAR_IDENTITY" in r.text


def test_upload_page_delete_cycle(client, headers):
    r = client.post("/fund-holdings/VTI/csv", json={"as_of_date": "2026-09-30", "csv_text": CSV}, headers=headers)
    assert r.status_code == 201 and r.json()["in_use"]["source"] == "csv"
    r = client.get("/fund-holdings/VTI/holdings?q=appl&limit=10", headers=headers)
    assert r.status_code == 200
    assert r.json()["total"] == 1 and r.json()["rows"][0]["holding_ticker"] == "AAPL"
    assert client.delete("/fund-holdings/VTI/snapshots/2026-09-30?source=csv", headers=headers).status_code == 204
    assert client.delete("/fund-holdings/VTI/snapshots/2026-09-30?source=csv", headers=headers).status_code == 404
    assert client.get("/fund-holdings/VTI/holdings", headers=headers).status_code == 404


def test_validation(client, headers):
    assert client.post("/fund-holdings/VTI/csv", json={"as_of_date": "2999-01-01", "csv_text": CSV},
                       headers=headers).status_code == 422
    assert client.post("/fund-holdings/VTI/csv", json={"as_of_date": "2026-09-30", "csv_text": ""},
                       headers=headers).status_code == 422
    assert client.delete("/fund-holdings/VTI/snapshots/2026-09-30", headers=headers).status_code == 422
    assert client.get("/fund-holdings/VTI/holdings?limit=501", headers=headers).status_code == 422


def test_refresh_is_rate_limited():
    assert rl._is_limited("/fund-holdings/refresh")
    assert not rl._is_limited("/fund-holdings")


def test_refresh_caps_ticker_list(client, headers):
    r = client.post("/fund-holdings/refresh", json={"tickers": [f"T{i}" for i in range(101)]}, headers=headers)
    assert r.status_code == 422


def test_refresh_while_another_runs_is_400(client, headers, monkeypatch):
    import fcntl, os
    monkeypatch.setenv("EDGAR_IDENTITY", "Test Client test@example.com")
    monkeypatch.setattr("src.services.fund_holdings.EdgarClient", FakeClient)
    fd = os.open(os.path.join(headers["X-Data-Dir"], ".fund_holdings_refresh.lock"), os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        r = client.post("/fund-holdings/refresh", json={}, headers=headers)
    finally:
        os.close(fd)
    assert r.status_code == 400 and "already running" in r.text


def test_put_symbol_contract(client, headers):
    client.post("/fund-holdings/VTI/csv", json={"as_of_date": "2026-09-30", "csv_text": CSV}, headers=headers)
    r = client.put("/fund-holdings/underlyings/TICKER:AAPL/symbol", json={"symbol": "7203.T"}, headers=headers)
    assert r.status_code == 200 and r.json()["symbol"] == "7203.T" and r.json()["symbol_source"] == "manual"
    r = client.put("/fund-holdings/underlyings/TICKER%3AMSFT/symbol", json={"symbol": "msft"}, headers=headers)
    assert r.status_code == 200 and r.json()["key"] == "TICKER:MSFT"
    assert client.put("/fund-holdings/underlyings/NOPE/symbol", json={"symbol": "X"}, headers=headers).status_code == 404
    assert client.put("/fund-holdings/underlyings/TICKER:AAPL/symbol", json={"symbol": "a b"},
                      headers=headers).status_code == 400
    assert client.get("/fund-holdings", headers=headers).json()["underlyings"]["total"] == 2


def test_put_symbol_400_while_locked(client, headers):
    from src.data.underlyings import underlyings_lock
    client.post("/fund-holdings/VTI/csv", json={"as_of_date": "2026-09-30", "csv_text": CSV}, headers=headers)
    with underlyings_lock(_get_db(headers["X-Data-Dir"])):
        r = client.put("/fund-holdings/underlyings/TICKER:AAPL/symbol", json={"symbol": "X"}, headers=headers)
    assert r.status_code == 400 and "already being updated" in r.text
