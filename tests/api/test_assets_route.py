"""HTTP contract of /assets (the security master)."""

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


def _seed(headers, ticker="VTI", **kw):
    kw.setdefault("asset_type", AssetType.ETF)
    _get_db(headers["X-Data-Dir"]).add_asset(Asset(ticker=ticker, name=ticker, **kw))


def test_list_is_empty_then_sorted(client: TestClient, headers) -> None:
    assert client.get("/assets", headers=headers).json() == {"assets": []}
    _seed(headers, "VTI"); _seed(headers, "BND")
    assert [a["ticker"] for a in client.get("/assets", headers=headers).json()["assets"]] == ["BND", "VTI"]


def test_create_returns_201_and_the_row(client: TestClient, headers) -> None:
    r = client.post("/assets", json={"ticker": "newco", "name": "New Co", "asset_type": "Stock"}, headers=headers)
    assert r.status_code == 201
    assert r.json() == {"ticker": "NEWCO", "name": "New Co", "asset_type": "Stock", "currency": "USD",
                        "sector": "", "income_rate": 0.0, "payment_frequency": 1,
                        "cusip": None, "isin": None, "edgar_id": None}


@pytest.mark.parametrize("ticker", ["VTI", "vti"])
def test_create_duplicate_is_409(client: TestClient, headers, ticker) -> None:
    _seed(headers)
    r = client.post("/assets", json={"ticker": ticker, "name": "Dup", "asset_type": "ETF"}, headers=headers)
    assert r.status_code == 409


def test_patch_changes_only_what_is_sent(client: TestClient, headers) -> None:
    _seed(headers, sector="Blend", income_rate=0.975, payment_frequency=4)
    r = client.patch("/assets/vti", json={"income_rate": 1.5}, headers=headers)
    assert r.status_code == 200
    assert (r.json()["income_rate"], r.json()["sector"], r.json()["payment_frequency"]) == (1.5, "Blend", 4)


def test_patch_unknown_ticker_is_404(client: TestClient, headers) -> None:
    assert client.patch("/assets/NOPE", json={"sector": "x"}, headers=headers).status_code == 404


@pytest.mark.parametrize("body", [
    {}, {"name": ""}, {"asset_type": "Banana"}, {"payment_frequency": 3},
    {"income_rate": -1}, {"income_rate": 10001},
])
def test_patch_bad_input_is_422(client: TestClient, headers, body) -> None:
    _seed(headers)
    assert client.patch("/assets/VTI", json=body, headers=headers).status_code == 422


@pytest.mark.parametrize("body", [
    {"ticker": "X", "name": "", "asset_type": "Stock"},
    {"ticker": "X", "name": "n", "asset_type": "Banana"},
    {"ticker": "bad ticker", "name": "n", "asset_type": "Stock"},
    {"ticker": "X", "name": "n", "asset_type": "Stock", "payment_frequency": 3},
])
def test_create_bad_input_is_422(client: TestClient, headers, body) -> None:
    assert client.post("/assets", json=body, headers=headers).status_code == 422


def test_create_duplicate_isin_is_409(client: TestClient, headers) -> None:
    body = {"name": "Apple", "asset_type": "Stock", "isin": "US0378331005"}
    assert client.post("/assets", json={"ticker": "AAPL", **body}, headers=headers).status_code == 201
    r = client.post("/assets", json={"ticker": "AAPL2", **body}, headers=headers)
    assert r.status_code == 409


def test_create_bad_isin_is_rejected(client: TestClient, headers) -> None:
    r = client.post("/assets", json={"ticker": "AAPL", "name": "Apple", "asset_type": "Stock",
                                     "isin": "US0378331006"}, headers=headers)
    assert r.status_code in (400, 422)
    assert "check digit" in r.text
