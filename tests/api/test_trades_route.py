"""HTTP contract of POST /trades: the status codes the Trades screen relies on."""

import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.models import Asset, AssetType
from src.services._db import _get_db


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def headers(tmp_path) -> dict[str, str]:
    return {"X-Data-Dir": str(tmp_path)}


@pytest.fixture(autouse=True)
def portfolio(client: TestClient, headers) -> None:
    assert client.post("/portfolios", json={"name": "P1"}, headers=headers).status_code == 201


def _trade(side="BUY", ticker="AAPL", qty=10, price=100, day="2024-03-01", portfolio="P1") -> dict:
    return {"portfolio_name": portfolio, "ticker": ticker, "side": side,
            "quantity": qty, "trade_price": price, "trade_date": day}


def test_post_trade_returns_201_and_the_list(client: TestClient, headers) -> None:
    r = client.post("/trades", json=_trade(), headers=headers)
    assert r.status_code == 201
    assert [t["ticker"] for t in r.json()["trades"]] == ["AAPL"]


def test_oversell_returns_400_with_message(client: TestClient, headers) -> None:
    client.post("/trades", json=_trade(qty=5), headers=headers)
    r = client.post("/trades", json=_trade(side="SELL", qty=6, day="2024-03-02"), headers=headers)
    assert r.status_code == 400
    assert "cannot sell" in r.json()["detail"]
    assert len(client.get("/trades", params={"portfolio_name": "P1"}, headers=headers).json()["trades"]) == 1


def test_backdate_over_opening_balance_returns_400(client: TestClient, headers) -> None:
    _get_db(headers["X-Data-Dir"]).add_asset(Asset(ticker="AAPL", name="Apple", asset_type=AssetType.STOCK))
    put = client.put(
        "/portfolios/P1/positions",
        json={"positions": [{"ticker": "AAPL", "quantity": 10, "cost_basis_per_share": 100}]},
        headers=headers,
    )
    assert put.status_code == 200
    assert client.post("/trades", json=_trade(), headers=headers).status_code == 201
    r = client.post("/trades", json=_trade(qty=1, day="2024-01-01"), headers=headers)
    assert r.status_code == 400
    assert "opening balance" in r.json()["detail"]


def test_unknown_portfolio_returns_404(client: TestClient, headers) -> None:
    r = client.post("/trades", json=_trade(portfolio="nope"), headers=headers)
    assert r.status_code == 404


def test_bad_ticker_returns_422(client: TestClient, headers) -> None:
    r = client.post("/trades", json=_trade(ticker="bad ticker!"), headers=headers)
    assert r.status_code == 422


def test_future_dated_trade_returns_400(client: TestClient, headers) -> None:
    r = client.post("/trades", json=_trade(day="2099-01-01"), headers=headers)
    assert r.status_code == 400
    assert "in the future" in r.json()["detail"]
