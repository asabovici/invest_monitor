"""CSV import is checked in full before anything is written (plan 2c).

Every refusal is a ``ValueError`` (a 400 over HTTP) that names the file row, and
leaves the assets, portfolios and positions tables exactly as they were.
"""

import pytest

from src.models import Asset, AssetType
from src.services._db import _get_db
from src.services.portfolios import (
    create_portfolio,
    get_portfolio,
    list_portfolio_names,
    load_portfolio_from_csv,
)

HEAD = "Ticker,Name,Type,Quantity,CostBasis,Currency,Sector"


def _snapshot(d: str):
    db = _get_db(d)
    return (
        sorted(db.list_portfolios()),
        db.get_all_assets().to_dict("records"),
        {n: [(p.asset.ticker, p.quantity, p.cost_basis) for p in db.get_portfolio(n).positions]
         for n in db.list_portfolios()},
    )


@pytest.mark.parametrize("csv, needle", [
    # a missing required column used to be a KeyError (500)
    ("Ticker,Name,Type,Quantity\nAAPL,Apple,Stock,1\n", "CostBasis"),
    # header only
    (HEAD + "\n", "no data rows"),
    # a bad Type on a later row used to leave the earlier rows in the security master
    (HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\nZZZ,Zed,Gadget,1,10,USD,Tech\n", "row 3"),
    # "1,000" is text, not a number (used to be a TypeError)
    (HEAD + '\nAAPL,Apple,Stock,"1,000",10,USD,Tech\n', "Quantity"),
    # quantity 0 used to divide by zero
    (HEAD + "\nAAPL,Apple,Stock,0,10,USD,Tech\n", "Quantity"),
    (HEAD + "\nAAPL,Apple,Stock,-5,10,USD,Tech\n", "Quantity"),
    (HEAD + "\nAAPL,Apple,Stock,1,-10,USD,Tech\n", "CostBasis"),
    (HEAD + "\nAAPL,Apple,Stock,inf,10,USD,Tech\n", "Quantity"),
    (HEAD + "\nAAPL,Apple,Stock,1,nan,USD,Tech\n", "CostBasis"),
    (HEAD + "\nAAPL,Apple,Stock,,10,USD,Tech\n", "Quantity"),
    (HEAD + "\n,Apple,Stock,1,10,USD,Tech\n", "Ticker"),
    (HEAD + "\nAAPL,,Stock,1,10,USD,Tech\n", "Name"),
    # a repeated ticker used to make two position rows
    (HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\naapl,Apple,Stock,2,10,USD,Tech\n", "more than once"),
    # constituents: weights missing, not numeric, or a different count
    (HEAD + ",ConstituentTickers,ConstituentWeights\nMIX,Mix,Fund,1,10,USD,Blend,\"A,B\",\n", "weights"),
    (HEAD + ",ConstituentTickers,ConstituentWeights\nMIX,Mix,Fund,1,10,USD,Blend,\"A,B\",\"0.5,x\"\n", "weights"),
    (HEAD + ",ConstituentTickers,ConstituentWeights\nMIX,Mix,Fund,1,10,USD,Blend,\"A,B\",\"1\"\n", "weights"),
])
def test_a_bad_csv_is_refused_and_writes_nothing(tmp_path, csv, needle) -> None:
    d = str(tmp_path)
    create_portfolio(d, "Existing")
    before = _snapshot(d)
    with pytest.raises(ValueError, match=needle) as exc:
        load_portfolio_from_csv(d, "Imported", csv)
    # 404/409 phrases would change the HTTP status from 400
    low = str(exc.value).lower()
    assert "not found" not in low and "does not exist" not in low and "already exists" not in low
    assert _snapshot(d) == before


def test_a_bad_csv_does_not_empty_an_existing_portfolio(tmp_path) -> None:
    d = str(tmp_path)
    load_portfolio_from_csv(d, "P", HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\n")
    before = _snapshot(d)
    with pytest.raises(ValueError):
        load_portfolio_from_csv(d, "P", HEAD + "\n")
    assert _snapshot(d) == before


def test_the_error_names_rows_and_stops_at_five_problems(tmp_path) -> None:
    rows = "".join(f"T{i},Co,Gadget,1,10,USD,X\n" for i in range(8))
    with pytest.raises(ValueError) as exc:
        load_portfolio_from_csv(str(tmp_path), "P", HEAD + "\n" + rows)
    msg = str(exc.value)
    assert "row 2" in msg and "row 6" in msg
    assert "row 7" not in msg
    assert "3 more" in msg


def test_a_numeric_looking_ticker_keeps_its_leading_zero(tmp_path) -> None:
    d = str(tmp_path)
    detail = load_portfolio_from_csv(d, "HK", HEAD + "\n0700,Tencent,Stock,1,10,HKD,Tech\n")
    assert [p.ticker for p in detail.positions] == ["0700"]


def test_cost_basis_is_the_total_and_is_stored_per_share(tmp_path) -> None:
    detail = load_portfolio_from_csv(str(tmp_path), "P", HEAD + "\nAAPL,Apple,Stock,4,1000,USD,Tech\n")
    assert detail.positions[0].cost_basis_per_share == 250


def test_a_bom_and_padded_headers_are_accepted(tmp_path) -> None:
    csv = "\ufeff Ticker , Name,Type,Quantity,CostBasis,Currency,Sector\nAAPL,Apple,Stock,1,10,USD,Tech\n"
    assert len(load_portfolio_from_csv(str(tmp_path), "P", csv).positions) == 1


def test_only_five_columns_are_required(tmp_path) -> None:
    detail = load_portfolio_from_csv(str(tmp_path), "P", "Ticker,Name,Type,Quantity,CostBasis\nAAPL,Apple,Stock,1,10\n")
    assert detail.positions[0].currency == "USD"
    assert detail.positions[0].sector in ("", None)


def test_a_blank_sector_or_currency_keeps_what_is_stored(tmp_path) -> None:
    d = str(tmp_path)
    _get_db(d).add_asset(Asset(ticker="VTI", name="Vanguard", asset_type=AssetType.ETF,
                               sector="Blend", currency="EUR"))
    load_portfolio_from_csv(d, "P", HEAD + "\nVTI,Vanguard,ETF,1,10,,\n")
    vti = _get_db(d).get_asset("VTI")
    assert (vti.sector, vti.currency) == ("Blend", "EUR")


def test_a_csv_with_a_sector_still_updates_it(tmp_path) -> None:
    d = str(tmp_path)
    _get_db(d).add_asset(Asset(ticker="VTI", name="Vanguard", asset_type=AssetType.ETF, sector="Blend"))
    load_portfolio_from_csv(d, "P", HEAD + "\nVTI,Vanguard,ETF,1,10,USD,Equity\n")
    assert _get_db(d).get_asset("VTI").sector == "Equity"


# ── CUSIP and ISIN ───────────────────────────────────────────────────────────

IDHEAD = HEAD + ",CUSIP,ISIN"
AAPL_ISIN, MSFT_ISIN = "US0378331005", "US5949181045"


def test_csv_import_stores_cusip_and_isin(tmp_path) -> None:
    d = str(tmp_path)
    load_portfolio_from_csv(d, "P", IDHEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech,037833100,us0378331005\n")
    aapl = _get_db(d).get_asset("AAPL")
    assert (aapl.cusip, aapl.isin) == ("037833100", AAPL_ISIN)


def test_csv_import_blank_identifier_keeps_stored(tmp_path) -> None:
    d = str(tmp_path)
    _get_db(d).add_asset(Asset(ticker="AAPL", name="Apple", asset_type=AssetType.STOCK,
                               cusip="037833100", isin=AAPL_ISIN, edgar_id="320193"))
    load_portfolio_from_csv(d, "P", IDHEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech,,\n")
    aapl = _get_db(d).get_asset("AAPL")
    assert (aapl.cusip, aapl.isin, aapl.edgar_id) == ("037833100", AAPL_ISIN, "320193")


def test_csv_import_without_identifier_columns_keeps_stored(tmp_path) -> None:
    d = str(tmp_path)
    _get_db(d).add_asset(Asset(ticker="AAPL", name="Apple", asset_type=AssetType.STOCK,
                               cusip="037833100", isin=AAPL_ISIN))
    load_portfolio_from_csv(d, "P", HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\n")
    aapl = _get_db(d).get_asset("AAPL")
    assert (aapl.cusip, aapl.isin) == ("037833100", AAPL_ISIN)


def test_csv_import_bad_isin_is_row_numbered_and_writes_nothing(tmp_path) -> None:
    d = str(tmp_path)
    create_portfolio(d, "Existing")
    before = _snapshot(d)
    csv = IDHEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech,,\nMSFT,Microsoft,Stock,1,10,USD,Tech,,US5949181046\n"
    with pytest.raises(ValueError, match="row 3: ISIN") as exc:
        load_portfolio_from_csv(d, "P", csv)
    assert "nothing was imported" in str(exc.value)
    assert _snapshot(d) == before


def test_csv_import_bad_cusip_is_row_numbered(tmp_path) -> None:
    with pytest.raises(ValueError, match="row 2: CUSIP"):
        load_portfolio_from_csv(str(tmp_path), "P", IDHEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech,037833101,\n")


def test_csv_import_isin_twice_in_file_is_refused(tmp_path) -> None:
    d = str(tmp_path)
    csv = (IDHEAD + f"\nAAPL,Apple,Stock,1,10,USD,Tech,,{AAPL_ISIN}\n"
           f"MSFT,Microsoft,Stock,1,10,USD,Tech,,{AAPL_ISIN}\n")
    with pytest.raises(ValueError, match="row 3: ISIN") as exc:
        load_portfolio_from_csv(d, "P", csv)
    assert "row 2" in str(exc.value)
    assert _get_db(d).list_portfolios() == []


def test_csv_import_isin_stored_on_another_ticker_is_refused(tmp_path) -> None:
    d = str(tmp_path)
    _get_db(d).add_asset(Asset(ticker="AAPL", name="Apple", asset_type=AssetType.STOCK, isin=AAPL_ISIN))
    before = _snapshot(d)
    csv = IDHEAD + f"\nMSFT,Microsoft,Stock,1,10,USD,Tech,,{MSFT_ISIN}\nXYZ,Xyz,Stock,1,10,USD,Tech,,{AAPL_ISIN}\n"
    with pytest.raises(ValueError, match=f"row 3: ISIN {AAPL_ISIN} is already on AAPL"):
        load_portfolio_from_csv(d, "P", csv)
    assert _snapshot(d) == before


def test_csv_import_same_ticker_same_isin_is_fine(tmp_path) -> None:
    d = str(tmp_path)
    _get_db(d).add_asset(Asset(ticker="AAPL", name="Apple", asset_type=AssetType.STOCK, isin=AAPL_ISIN))
    load_portfolio_from_csv(d, "P", IDHEAD + f"\nAAPL,Apple,Stock,1,10,USD,Tech,,{AAPL_ISIN}\n")
    assert _get_db(d).get_asset("AAPL").isin == AAPL_ISIN


# ── replace_existing ─────────────────────────────────────────────────────────

ONE = HEAD + "\nVTI,Vanguard,ETF,1,10,USD,Blend\n"


def test_replace_existing_false_refuses_an_existing_name_and_writes_nothing(tmp_path) -> None:
    d = str(tmp_path)
    load_portfolio_from_csv(d, "P", HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\n")
    before = _snapshot(d)
    with pytest.raises(ValueError, match="already exists"):
        load_portfolio_from_csv(d, "P", ONE, replace_existing=False)
    assert _snapshot(d) == before


def test_replace_existing_false_still_creates_a_new_name(tmp_path) -> None:
    d = str(tmp_path)
    assert load_portfolio_from_csv(d, "Fresh", ONE, replace_existing=False).name == "Fresh"
    assert list_portfolio_names(d) == ["Fresh"]


def test_replace_is_the_default_and_keeps_trades(tmp_path) -> None:
    d = str(tmp_path)
    load_portfolio_from_csv(d, "P", HEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech\n")
    assert [p.ticker for p in load_portfolio_from_csv(d, "P", ONE).positions] == ["VTI"]
    assert [p.ticker for p in get_portfolio(d, "P").positions] == ["VTI"]


def test_csv_import_isin_owner_check_ignores_ticker_case(tmp_path) -> None:
    d = str(tmp_path)
    _get_db(d).add_asset(Asset(ticker="aapl", name="Apple", asset_type=AssetType.STOCK, isin=AAPL_ISIN))
    detail = load_portfolio_from_csv(d, "P", IDHEAD + "\nAAPL,Apple,Stock,1,10,USD,Tech,,us0378331005\n")
    assert len(detail.positions) == 1
