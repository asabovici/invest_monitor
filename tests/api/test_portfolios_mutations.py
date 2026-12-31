"""Tests for /portfolios mutation routes via FastAPI TestClient."""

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


def test_create_then_get(client: TestClient, headers) -> None:
    r = client.post("/portfolios", json={"name": "P1"}, headers=headers)
    assert r.status_code == 201
    assert r.json()["name"] == "P1"
    assert r.json()["positions"] == []
    r2 = client.get("/portfolios/P1", headers=headers)
    assert r2.status_code == 200


def test_create_duplicate_returns_409(client: TestClient, headers) -> None:
    client.post("/portfolios", json={"name": "Dup"}, headers=headers)
    r = client.post("/portfolios", json={"name": "Dup"}, headers=headers)
    assert r.status_code == 409


def test_create_empty_name_returns_422(client: TestClient, headers) -> None:
    """Pydantic min_length=1 rejects empty before service runs."""
    r = client.post("/portfolios", json={"name": ""}, headers=headers)
    assert r.status_code == 422


def test_delete_returns_204(client: TestClient, headers) -> None:
    client.post("/portfolios", json={"name": "Goner"}, headers=headers)
    r = client.delete("/portfolios/Goner", headers=headers)
    assert r.status_code == 204


def test_delete_missing_returns_404(client: TestClient, headers) -> None:
    r = client.delete("/portfolios/never-was", headers=headers)
    assert r.status_code == 404


def test_load_csv_creates_portfolio(client: TestClient, headers) -> None:
    csv_text = (
        "Ticker,Name,Type,Quantity,CostBasis,Currency,Sector\n"
        "AAPL,Apple Inc,Stock,10,1500,USD,Technology\n"
    )
    r = client.post(
        "/portfolios/load-csv",
        json={"name": "FromCSV", "csv_text": csv_text},
        headers=headers,
    )
    assert r.status_code == 201
    body = r.json()
    assert body["name"] == "FromCSV"
    assert any(p["ticker"] == "AAPL" for p in body["positions"])


def test_update_positions_replaces(client: TestClient, headers) -> None:
    client.post("/portfolios", json={"name": "Editable"}, headers=headers)
    _get_db(headers["X-Data-Dir"]).add_asset(
        Asset(ticker="VTI", name="Vanguard Total Market", asset_type=AssetType.ETF))
    payload = {
        "positions": [
            {
                "ticker": "VTI", "quantity": 10, "cost_basis_per_share": 200.0,
                "asset_type": "ETF", "name": "Vanguard Total Market",
            },
        ],
    }
    r = client.put("/portfolios/Editable/positions", json=payload, headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert [p["ticker"] for p in body["positions"]] == ["VTI"]


def test_update_positions_on_missing_returns_404(client: TestClient, headers) -> None:
    r = client.put(
        "/portfolios/missing-xyz/positions",
        json={"positions": []},
        headers=headers,
    )
    assert r.status_code == 404


def test_update_positions_unknown_ticker_returns_400(client: TestClient, headers) -> None:
    client.post("/portfolios", json={"name": "Editable"}, headers=headers)
    r = client.put(
        "/portfolios/Editable/positions",
        json={"positions": [{"ticker": "NOPE", "quantity": 1, "cost_basis_per_share": 1.0}]},
        headers=headers,
    )
    assert r.status_code == 400
    assert "Unknown ticker(s): NOPE" in r.json()["detail"]


def test_awkward_name_round_trips_through_encoded_paths(client: TestClient, headers) -> None:
    from urllib.parse import quote
    name = "A&B 100% #1?"
    assert client.post("/portfolios", json={"name": name}, headers=headers).status_code == 201
    encoded = quote(name, safe="")
    assert client.get(f"/portfolios/{encoded}", headers=headers).json()["name"] == name
    assert client.delete(f"/portfolios/{encoded}", headers=headers).status_code == 204
    assert client.get(f"/portfolios/{encoded}", headers=headers).status_code == 404


def test_create_rejects_slash_in_name_with_400(client: TestClient, headers) -> None:
    r = client.post("/portfolios", json={"name": "a/b"}, headers=headers)
    assert r.status_code == 400
    assert "cannot contain" in r.json()["detail"]


# ── per-position routes ──────────────────────────────────────────────────────


def _seed(headers, ticker="VTI", **kw):
    kw.setdefault("asset_type", AssetType.ETF)
    _get_db(headers["X-Data-Dir"]).add_asset(Asset(ticker=ticker, name=ticker, **kw))


@pytest.fixture
def held(client: TestClient, headers) -> str:
    """Portfolio 'P' holding 10 VTI at 100."""
    client.post("/portfolios", json={"name": "P"}, headers=headers)
    _seed(headers)
    r = client.post("/portfolios/P/positions",
                    json={"ticker": "VTI", "quantity": 10, "cost_basis_per_share": 100}, headers=headers)
    assert r.status_code == 201
    return "P"


def test_add_position_returns_201_and_the_portfolio(client: TestClient, headers, held) -> None:
    r = client.post("/portfolios/P/positions",
                    json={"ticker": "vti", "quantity": 10, "cost_basis_per_share": 200}, headers=headers)
    assert r.status_code == 201
    [p] = r.json()["positions"]
    assert (p["ticker"], p["quantity"], p["cost_basis_per_share"]) == ("VTI", 20.0, 150.0)


def test_add_unknown_ticker_without_name_is_400(client: TestClient, headers, held) -> None:
    r = client.post("/portfolios/P/positions",
                    json={"ticker": "NOPE", "quantity": 1, "cost_basis_per_share": 1}, headers=headers)
    assert r.status_code == 400 and "Unknown ticker NOPE" in r.json()["detail"]


def test_patch_position_changes_only_what_is_sent(client: TestClient, headers, held) -> None:
    r = client.patch("/portfolios/P/positions/vti", json={"quantity": 12}, headers=headers)
    assert r.status_code == 200
    [p] = r.json()["positions"]
    assert (p["quantity"], p["cost_basis_per_share"]) == (12.0, 100.0)


@pytest.mark.parametrize("body", ['{}', '{"quantity": 0}', '{"quantity": -1}', '{"cost_basis_per_share": -1}'])
def test_patch_position_rejects_bad_numbers_with_422(client: TestClient, headers, held, body) -> None:
    r = client.patch("/portfolios/P/positions/VTI", content=body,
                     headers={**headers, "Content-Type": "application/json"})
    assert r.status_code == 422


@pytest.mark.parametrize("body", ['{"quantity": NaN}', '{"quantity": Infinity}', '{"cost_basis_per_share": -Infinity}'])
def test_patch_position_rejects_non_finite_numbers_and_changes_nothing(client: TestClient, headers, held, body) -> None:
    """A NaN or Infinity body comes back as a 400 ("Out of range float values are not
    JSON compliant"), not a 422, and nothing is changed. That is observed behaviour;
    the mechanism is not asserted here."""
    r = client.patch("/portfolios/P/positions/VTI", content=body,
                     headers={**headers, "Content-Type": "application/json"})
    assert r.status_code == 400
    [p] = client.get("/portfolios/P", headers=headers).json()["positions"]
    assert (p["quantity"], p["cost_basis_per_share"]) == (10.0, 100.0)


def test_delete_position_returns_the_portfolio(client: TestClient, headers, held) -> None:
    r = client.delete("/portfolios/P/positions/VTI", headers=headers)
    assert r.status_code == 200 and r.json()["positions"] == []


def test_position_routes_are_404_for_unheld_ticker_and_unknown_portfolio(client: TestClient, headers, held) -> None:
    assert client.patch("/portfolios/P/positions/NOPE", json={"quantity": 1}, headers=headers).status_code == 404
    assert client.delete("/portfolios/P/positions/NOPE", headers=headers).status_code == 404
    assert client.patch("/portfolios/zzz/positions/VTI", json={"quantity": 1}, headers=headers).status_code == 404
    assert client.delete("/portfolios/zzz/positions/VTI", headers=headers).status_code == 404
    r = client.post("/portfolios/zzz/positions",
                    json={"ticker": "VTI", "quantity": 1, "cost_basis_per_share": 1}, headers=headers)
    assert r.status_code == 404


def test_a_name_differing_only_by_case_is_a_409_naming_the_stored_spelling(client, headers) -> None:
    assert client.post("/portfolios", json={"name": "Tech"}, headers=headers).status_code == 201
    r = client.post("/portfolios", json={"name": "tech"}, headers=headers)
    assert r.status_code == 409
    assert "'Tech'" in r.json()["detail"]
    csv = "Ticker,Name,Type,Quantity,CostBasis,Currency,Sector\nVTI,Vanguard,ETF,1,10,USD,Blend\n"
    r = client.post("/portfolios/load-csv", json={"name": "TECH", "csv_text": csv}, headers=headers)
    assert r.status_code == 409, r.text
    assert [p["name"] for p in client.get("/portfolios", headers=headers).json()] == ["Tech"]


_CSV_HEAD = "Ticker,Name,Type,Quantity,CostBasis,Currency,Sector"


def test_load_csv_with_a_bad_row_is_a_400_naming_the_row(client: TestClient, headers) -> None:
    csv = _CSV_HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\nZZZ,Zed,Gadget,1,10,USD,Tech\n"
    r = client.post("/portfolios/load-csv", json={"name": "P", "csv_text": csv}, headers=headers)
    assert r.status_code == 400
    assert "row 3" in r.json()["detail"]
    assert client.get("/portfolios", headers=headers).json() == []
    assert client.get("/assets", headers=headers).json()["assets"] == []


def test_load_csv_missing_a_column_is_a_400_not_a_500(client: TestClient, headers) -> None:
    r = client.post("/portfolios/load-csv",
                    json={"name": "P", "csv_text": "Ticker,Name\nAAPL,Apple\n"}, headers=headers)
    assert r.status_code == 400
    assert "Type" in r.json()["detail"]


def test_load_csv_replace_existing_false_is_a_409_and_changes_nothing(client: TestClient, headers) -> None:
    csv = _CSV_HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\n"
    assert client.post("/portfolios/load-csv", json={"name": "P", "csv_text": csv}, headers=headers).status_code == 201
    other = _CSV_HEAD + "\nVTI,Vanguard,ETF,1,10,USD,Blend\n"
    r = client.post("/portfolios/load-csv",
                    json={"name": "P", "csv_text": other, "replace_existing": False}, headers=headers)
    assert r.status_code == 409
    assert [p["ticker"] for p in client.get("/portfolios/P", headers=headers).json()["positions"]] == ["AAPL"]
    # without the flag it still replaces
    r = client.post("/portfolios/load-csv", json={"name": "P", "csv_text": other}, headers=headers)
    assert r.status_code == 201
    assert [p["ticker"] for p in r.json()["positions"]] == ["VTI"]
