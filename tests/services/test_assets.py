"""Security master service: list, create, and update one asset's row."""

import pandas as pd
import pytest
from pydantic import ValidationError

from src.models import Asset, AssetType, Constituent
from src.services._db import _get_db
from src.services.assets import create_asset, list_assets, update_asset
from src.services.schemas.asset import CreateAssetRequest, UpdateAssetRequest


def _seed(d: str, ticker: str, **kw) -> None:
    kw.setdefault("asset_type", AssetType.ETF)
    _get_db(d).add_asset(Asset(ticker=ticker, name=kw.pop("name", ticker), **kw))


def _frame(d: str) -> pd.DataFrame:
    return _get_db(d).get_all_assets().sort_values("ticker").reset_index(drop=True)


def _row(d: str, ticker: str):
    return list_assets(d).assets and next(a for a in list_assets(d).assets if a.ticker == ticker)


def test_list_assets_is_empty_then_sorted_by_ticker(tmp_path) -> None:
    d = str(tmp_path)
    assert list_assets(d).assets == []
    _seed(d, "VTI"); _seed(d, "AAPL", asset_type=AssetType.STOCK); _seed(d, "BND")
    assert [a.ticker for a in list_assets(d).assets] == ["AAPL", "BND", "VTI"]


def test_create_asset_applies_defaults_and_upper_cases_the_ticker(tmp_path) -> None:
    d = str(tmp_path)
    row = create_asset(d, CreateAssetRequest(ticker="newco", name="New Co", asset_type="Stock"))
    assert (row.ticker, row.name, row.asset_type, row.currency, row.sector) == ("NEWCO", "New Co", "Stock", "USD", "")
    assert (row.income_rate, row.payment_frequency) == (0.0, 1)
    assert [a.ticker for a in list_assets(d).assets] == ["NEWCO"]


def test_create_asset_with_every_field(tmp_path) -> None:
    d = str(tmp_path)
    row = create_asset(d, CreateAssetRequest(
        ticker="VTI", name="Vanguard Total", asset_type="ETF", currency="USD",
        sector="Blend", income_rate=0.975, payment_frequency=4))
    assert (row.sector, row.income_rate, row.payment_frequency) == ("Blend", 0.975, 4)


@pytest.mark.parametrize("again", ["VTI", "vti"])
def test_create_duplicate_ticker_is_refused_in_any_case(tmp_path, again) -> None:
    d = str(tmp_path); _seed(d, "VTI")
    before = _frame(d)
    with pytest.raises(ValueError, match="already exists"):
        create_asset(d, CreateAssetRequest(ticker=again, name="Dup", asset_type="ETF"))
    assert _frame(d).equals(before)


def test_update_changes_only_the_fields_sent(tmp_path) -> None:
    d = str(tmp_path)
    _seed(d, "VTI", name="Vanguard Total", sector="Blend", income_rate=0.975, payment_frequency=4)
    _seed(d, "BND", name="Bonds", income_rate=3.5)
    others_before = _frame(d).set_index("ticker").loc[["BND"]]
    row = update_asset(d, "VTI", UpdateAssetRequest(income_rate=1.1))
    assert (row.name, row.sector, row.payment_frequency, row.income_rate) == ("Vanguard Total", "Blend", 4, 1.1)
    assert _frame(d).set_index("ticker").loc[["BND"]].equals(others_before)


def test_update_can_change_every_field(tmp_path) -> None:
    d = str(tmp_path); _seed(d, "VTI")
    row = update_asset(d, "VTI", UpdateAssetRequest(
        name="Renamed", asset_type="Fund", currency="EUR", sector="Tech", income_rate=2.0, payment_frequency=12))
    assert (row.name, row.asset_type, row.currency, row.sector, row.income_rate, row.payment_frequency) == (
        "Renamed", "Fund", "EUR", "Tech", 2.0, 12)


def test_update_keeps_a_composite_funds_constituents(tmp_path) -> None:
    d = str(tmp_path)
    _seed(d, "MIX", asset_type=AssetType.FUND,
          constituents=[Constituent(ticker="VTI", weight=0.6), Constituent(ticker="BND", weight=0.4)])
    update_asset(d, "MIX", UpdateAssetRequest(name="Mix Renamed", income_rate=1.0))
    frame = pd.read_parquet(_get_db(d)._constituents_path())
    assert len(frame[frame["parent_ticker"] == "MIX"]) == 2


def test_update_matches_the_ticker_case_insensitively(tmp_path) -> None:
    d = str(tmp_path); _seed(d, "VTI")
    assert update_asset(d, "vti", UpdateAssetRequest(sector="Blend")).ticker == "VTI"


def test_update_unknown_ticker_does_not_exist(tmp_path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        update_asset(str(tmp_path), "NOPE", UpdateAssetRequest(sector="x"))


@pytest.mark.parametrize("kwargs", [
    dict(ticker="X", name="", asset_type="Stock"),
    dict(ticker="X", name="   ", asset_type="Stock"),
    dict(ticker="X", name="n", asset_type="Banana"),
    dict(ticker="bad ticker", name="n", asset_type="Stock"),
    dict(ticker="X", name="n", asset_type="Stock", payment_frequency=3),
    dict(ticker="X", name="n", asset_type="Stock", income_rate=-0.01),
    dict(ticker="X", name="n", asset_type="Stock", income_rate=10001),
    dict(ticker="X", name="n", asset_type="Stock", income_rate=float("nan")),
])
def test_create_request_rejects_bad_input(kwargs) -> None:
    with pytest.raises(ValidationError):
        CreateAssetRequest(**kwargs)


@pytest.mark.parametrize("kwargs", [
    {}, dict(name=""), dict(asset_type="Banana"), dict(payment_frequency=5),
    dict(income_rate=-1), dict(income_rate=10001), dict(income_rate=float("inf")),
])
def test_update_request_rejects_bad_input(kwargs) -> None:
    with pytest.raises(ValidationError):
        UpdateAssetRequest(**kwargs)


# ── deferred minors: explicit nulls and blank currency ───────────────────────

@pytest.mark.parametrize("field", ["name", "asset_type", "currency", "sector", "income_rate", "payment_frequency"])
def test_update_refuses_an_explicit_null(field) -> None:
    with pytest.raises(ValidationError):
        UpdateAssetRequest(**{field: None})


def test_update_with_a_field_left_out_is_still_fine() -> None:
    assert UpdateAssetRequest(sector="Tech").sector == "Tech"


@pytest.mark.parametrize("cls,extra", [(CreateAssetRequest, dict(ticker="X", name="n", asset_type="Stock")),
                                        (UpdateAssetRequest, {})])
def test_a_currency_of_spaces_is_refused_and_padding_is_stripped(cls, extra) -> None:
    with pytest.raises(ValidationError):
        cls(currency="   ", **extra)
    assert cls(currency=" EUR ", **extra).currency == "EUR"


def test_identifiers_are_normalised_and_stored(tmp_path) -> None:
    d = str(tmp_path)
    row = create_asset(d, CreateAssetRequest(
        ticker="AAPL", name="Apple", asset_type="Stock", cusip="037833100", isin="us0378331005"))
    assert (row.cusip, row.isin, row.edgar_id) == ("037833100", "US0378331005", None)


def test_update_with_empty_isin_clears_it(tmp_path) -> None:
    d = str(tmp_path)
    create_asset(d, CreateAssetRequest(ticker="AAPL", name="Apple", asset_type="Stock", isin="US0378331005"))
    row = update_asset(d, "AAPL", UpdateAssetRequest(isin=""))
    assert row.isin is None


def test_bad_isin_check_digit_is_a_value_error() -> None:
    with pytest.raises(ValueError, match="check digit"):
        CreateAssetRequest(ticker="AAPL", name="Apple", asset_type="Stock", isin="US0378331006")


def test_duplicate_isin_already_exists(tmp_path) -> None:
    d = str(tmp_path)
    create_asset(d, CreateAssetRequest(ticker="AAPL", name="Apple", asset_type="Stock", isin="US0378331005"))
    with pytest.raises(ValueError, match="already exists"):
        create_asset(d, CreateAssetRequest(ticker="AAPL2", name="Apple 2", asset_type="Stock", isin="us0378331005"))


def test_edgar_id_only_for_etf_and_fund(tmp_path) -> None:
    d = str(tmp_path)
    with pytest.raises(ValueError, match="only for ETF and Fund"):
        create_asset(d, CreateAssetRequest(ticker="AAPL", name="Apple", asset_type="Stock", edgar_id="S000002848"))
    row = create_asset(d, CreateAssetRequest(ticker="VTI", name="V", asset_type="ETF", edgar_id="s000002848"))
    assert row.edgar_id == "S000002848"
