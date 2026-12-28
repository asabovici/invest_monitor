"""Tests for portfolio mutation services (slice 2)."""

import pytest

import pandas as pd

from src.models import Asset, AssetType, Constituent
from src.services._db import _get_db
from src.services.schemas.portfolio import PositionInput
from src.services.portfolios import (
    create_portfolio,
    delete_portfolio,
    get_portfolio,
    list_portfolio_names,
    load_portfolio_from_csv,
    update_positions,
)


# ── create / delete ──────────────────────────────────────────────────────────


def test_create_portfolio_creates_empty(tmp_path) -> None:
    data_dir = str(tmp_path)
    detail = create_portfolio(data_dir, "Test PF")
    assert detail.name == "Test PF"
    assert detail.positions == []
    assert detail.total_cost == 0
    assert "Test PF" in list_portfolio_names(data_dir)


def test_create_portfolio_raises_on_duplicate(tmp_path) -> None:
    data_dir = str(tmp_path)
    create_portfolio(data_dir, "Dup")
    with pytest.raises(ValueError, match="already exists"):
        create_portfolio(data_dir, "Dup")


def test_create_portfolio_raises_on_empty_name(tmp_path) -> None:
    with pytest.raises(ValueError, match="required"):
        create_portfolio(str(tmp_path), "   ")


def test_delete_portfolio_removes_it(tmp_path) -> None:
    data_dir = str(tmp_path)
    create_portfolio(data_dir, "Goner")
    delete_portfolio(data_dir, "Goner")
    assert "Goner" not in list_portfolio_names(data_dir)


def test_delete_portfolio_raises_on_missing(tmp_path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        delete_portfolio(str(tmp_path), "never-was")


# ── load_portfolio_from_csv ──────────────────────────────────────────────────


_SAMPLE_CSV = """Ticker,Name,Type,Quantity,CostBasis,Currency,Sector
AAPL,Apple Inc,Stock,10,1500,USD,Technology
BND,Vanguard Total Bond,ETF,50,4000,USD,Fixed Income
"""


def test_load_portfolio_from_csv_creates_with_positions(tmp_path) -> None:
    data_dir = str(tmp_path)
    detail = load_portfolio_from_csv(data_dir, "From CSV", _SAMPLE_CSV)
    assert detail.name == "From CSV"
    tickers = {p.ticker for p in detail.positions}
    assert tickers == {"AAPL", "BND"}
    aapl = next(p for p in detail.positions if p.ticker == "AAPL")
    # CostBasis 1500 over 10 shares → per-share 150
    assert aapl.cost_basis_per_share == pytest.approx(150.0)
    assert aapl.asset_type == "Stock"
    assert aapl.sector == "Technology"


def test_load_portfolio_from_csv_replaces_existing(tmp_path) -> None:
    data_dir = str(tmp_path)
    load_portfolio_from_csv(data_dir, "Twice", _SAMPLE_CSV)
    smaller_csv = "Ticker,Name,Type,Quantity,CostBasis,Currency,Sector\nAAPL,Apple,Stock,1,200,USD,Technology\n"
    detail = load_portfolio_from_csv(data_dir, "Twice", smaller_csv)
    assert [p.ticker for p in detail.positions] == ["AAPL"]


def test_load_portfolio_from_csv_rejects_empty(tmp_path) -> None:
    with pytest.raises(ValueError, match="empty"):
        load_portfolio_from_csv(str(tmp_path), "Bad", "   ")


# ── update_positions ─────────────────────────────────────────────────────────


def _seed_asset(data_dir: str, ticker: str, **kw) -> None:
    """Put an asset in the security master. PUT positions no longer creates them."""
    kw.setdefault("asset_type", AssetType.ETF)
    _get_db(data_dir).add_asset(Asset(ticker=ticker, name=kw.pop("name", ticker), **kw))


def test_update_positions_replaces_all(tmp_path) -> None:
    data_dir = str(tmp_path)
    create_portfolio(data_dir, "Holdings")
    _seed_asset(data_dir, "VTI", name="Vanguard Total Market")
    _seed_asset(data_dir, "BND", name="Vanguard Total Bond")
    update_positions(
        data_dir,
        "Holdings",
        [
            PositionInput(
                ticker="VTI", quantity=10, cost_basis_per_share=200.0,
                asset_type="ETF", name="Vanguard Total Market",
            ),
            PositionInput(
                ticker="BND", quantity=5, cost_basis_per_share=80.0,
                asset_type="ETF", name="Vanguard Total Bond",
            ),
        ],
    )
    detail = get_portfolio(data_dir, "Holdings")
    assert {p.ticker for p in detail.positions} == {"VTI", "BND"}
    assert detail.total_cost == pytest.approx(10 * 200.0 + 5 * 80.0)


def test_update_positions_empty_list_clears_portfolio(tmp_path) -> None:
    data_dir = str(tmp_path)
    create_portfolio(data_dir, "Empty Me")
    _seed_asset(data_dir, "VTI")
    update_positions(
        data_dir, "Empty Me",
        [PositionInput(ticker="VTI", quantity=1, cost_basis_per_share=100.0, asset_type="ETF")],
    )
    update_positions(data_dir, "Empty Me", [])
    detail = get_portfolio(data_dir, "Empty Me")
    assert detail.positions == []


def test_update_positions_raises_on_missing_portfolio(tmp_path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        update_positions(str(tmp_path), "never-created", [])


# ── PUT touches only position data ───────────────────────────────────────────


def _assets(data_dir: str):
    return _get_db(data_dir).get_all_assets().sort_values("ticker").reset_index(drop=True)


def _stored(data_dir: str, ticker: str):
    return _assets(data_dir).set_index("ticker").loc[ticker]


def _put(data_dir: str, name: str, *inputs: PositionInput):
    return update_positions(data_dir, name, list(inputs))


def test_put_positions_keeps_income_rate_and_frequency(tmp_path) -> None:
    d = str(tmp_path)
    create_portfolio(d, "P")
    _seed_asset(d, "VTI", name="Vanguard Total", sector="Blend", income_rate=0.975, payment_frequency=4)
    _put(d, "P", PositionInput(ticker="VTI", quantity=10, cost_basis_per_share=200.0))
    row = _stored(d, "VTI")
    assert (row["income_rate"], int(row["payment_frequency"]), row["sector"]) == (0.975, 4, "Blend")


def test_put_positions_keeps_constituents(tmp_path) -> None:
    d = str(tmp_path)
    create_portfolio(d, "P")
    _seed_asset(d, "MIX", asset_type=AssetType.FUND,
                constituents=[Constituent(ticker="VTI", weight=0.6), Constituent(ticker="BND", weight=0.4)])
    _put(d, "P", PositionInput(ticker="MIX", quantity=5, cost_basis_per_share=50.0))
    frame = pd.read_parquet(_get_db(d)._constituents_path())
    assert len(frame[frame["parent_ticker"] == "MIX"]) == 2


def test_put_positions_ignores_payload_asset_fields(tmp_path) -> None:
    d = str(tmp_path)
    create_portfolio(d, "P")
    _seed_asset(d, "VTI", name="Vanguard Total", sector="Blend")
    _put(d, "P", PositionInput(ticker="VTI", quantity=1, cost_basis_per_share=1.0,
                               asset_type="Stock", name="Something Else", sector="Other", currency="EUR"))
    row = _stored(d, "VTI")
    assert (row["asset_type"], row["name"], row["sector"], row["currency"]) == ("ETF", "Vanguard Total", "Blend", "USD")


def test_put_positions_writes_no_asset_row(tmp_path) -> None:
    d = str(tmp_path)
    create_portfolio(d, "P")
    _seed_asset(d, "VTI", income_rate=1.0, payment_frequency=2)
    _seed_asset(d, "BND")
    before = _assets(d)
    _put(d, "P", PositionInput(ticker="VTI", quantity=1, cost_basis_per_share=1.0),
         PositionInput(ticker="BND", quantity=2, cost_basis_per_share=2.0))
    assert _assets(d).equals(before)


def test_put_positions_rejects_unknown_ticker_and_writes_nothing(tmp_path) -> None:
    d = str(tmp_path)
    create_portfolio(d, "P")
    _seed_asset(d, "VTI")
    _put(d, "P", PositionInput(ticker="VTI", quantity=3, cost_basis_per_share=10.0))
    before = _assets(d)
    with pytest.raises(ValueError, match=r"Unknown ticker\(s\): NEW1, NEW2"):
        _put(d, "P", PositionInput(ticker="VTI", quantity=9, cost_basis_per_share=99.0),
             PositionInput(ticker="NEW1", quantity=1, cost_basis_per_share=1.0),
             PositionInput(ticker="NEW2", quantity=1, cost_basis_per_share=1.0))
    detail = get_portfolio(d, "P")
    assert [(p.ticker, p.quantity) for p in detail.positions] == [("VTI", 3.0)]
    assert _assets(d).equals(before)


def test_put_positions_streamlit_shape_still_works(tmp_path) -> None:
    """src/app.py builds each input from the stored asset, so every ticker already exists."""
    d = str(tmp_path)
    create_portfolio(d, "P")
    _seed_asset(d, "AAPL", name="Apple", asset_type=AssetType.STOCK, sector="Technology")
    detail = _put(d, "P", PositionInput(ticker="AAPL", quantity=2, cost_basis_per_share=150.0,
                                        name="Apple", asset_type="Stock", sector="Technology", currency="USD"))
    assert [p.ticker for p in detail.positions] == ["AAPL"]


def test_put_positions_keeps_portfolio_created_at(tmp_path) -> None:
    """created_at orders the portfolio list; a position edit must not reshuffle it."""
    d = str(tmp_path)
    create_portfolio(d, "Old")
    _seed_asset(d, "VTI")
    before = pd.read_parquet(_get_db(d)._portfolios_path()).set_index("name").loc["Old", "created_at"]
    _put(d, "Old", PositionInput(ticker="VTI", quantity=1, cost_basis_per_share=1.0))
    after = pd.read_parquet(_get_db(d)._portfolios_path()).set_index("name").loc["Old", "created_at"]
    assert after == before


def test_put_positions_matches_ticker_case_insensitively(tmp_path) -> None:
    d = str(tmp_path)
    create_portfolio(d, "P")
    _seed_asset(d, "AAPL", asset_type=AssetType.STOCK)
    detail = _put(d, "P", PositionInput(ticker="aapl", quantity=2, cost_basis_per_share=10.0))
    assert [p.ticker for p in detail.positions] == ["AAPL"]


# ── portfolio names ──────────────────────────────────────────────────────────

from datetime import date
from urllib.parse import quote

from src.services.schemas.trade import RecordTradeRequest
from src.services.trades import list_trades, record_trade


@pytest.mark.parametrize("bad", ["a/b", "a\\b", "line\nbreak", "tab\there", "nul\x00x"])
def test_create_rejects_slash_backslash_and_control_characters(tmp_path, bad) -> None:
    with pytest.raises(ValueError, match="cannot contain"):
        create_portfolio(str(tmp_path), bad)
    assert list_portfolio_names(str(tmp_path)) == []


def test_create_rejects_names_over_64_characters(tmp_path) -> None:
    with pytest.raises(ValueError, match="limited to 64 characters"):
        create_portfolio(str(tmp_path), "x" * 65)
    create_portfolio(str(tmp_path), "y" * 64)  # the limit itself is fine


@pytest.mark.parametrize("name", ["A&B 100% #1?", "Retirement 2040", "naïve café ☕"])
def test_create_accepts_awkward_but_safe_names(tmp_path, name) -> None:
    create_portfolio(str(tmp_path), name)
    assert get_portfolio(str(tmp_path), name).name == name


def test_csv_import_applies_the_same_name_rules(tmp_path) -> None:
    with pytest.raises(ValueError, match="cannot contain"):
        load_portfolio_from_csv(str(tmp_path), "a/b", "ticker,quantity,cost_basis\nAAPL,1,1\n")


# ── delete removes every trace ───────────────────────────────────────────────


def _populate(d: str, name: str) -> None:
    """One row for ``name`` in each of the six per-portfolio tables."""
    create_portfolio(d, name)
    db = _get_db(d)
    record_trade(d, RecordTradeRequest(
        portfolio_name=name, ticker="VTI", side="BUY", quantity=2, trade_price=10.0,
        trade_date=date(2024, 1, 2),
    ))
    if "G" not in db.list_groups():
        db.create_group("G")
    db.add_to_group("G", name)
    db.save_daily_portfolio_metrics(pd.DataFrame([{
        "date": pd.Timestamp("2024-01-02"), "portfolio_name": name, "total_value": 20.0,
        "daily_return": 0.0, "cum_return": 0.0, "rolling_vol_21d": 0.0,
        "drawdown": 0.0, "max_drawdown": 0.0,
    }]))
    db.save_daily_attribution(pd.DataFrame([{
        "date": pd.Timestamp("2024-01-02"), "portfolio_name": name, "ticker": "VTI",
        "weight": 1.0, "position_return": 0.0, "contribution_to_return": 0.0,
        "asset_type": "Stock", "sector": "",
    }]))


def _rows_for(d: str, name: str) -> dict[str, int]:
    db = _get_db(d)
    positions = pd.read_parquet(db._positions_path())
    return {
        "portfolio": int(name in db.list_portfolios()),
        "positions": int((positions["portfolio_name"] == name).sum()),
        "trades": len(db.list_trades(portfolio_name=name)),
        "groups": len(db.get_groups_for_portfolio(name)),
        "metrics": len(db.get_daily_portfolio_metrics(portfolio_name=name)),
        "attribution": len(db.get_daily_attribution(portfolio_name=name)),
    }


def test_delete_removes_every_trace_of_the_portfolio(tmp_path) -> None:
    d = str(tmp_path)
    _populate(d, "P1")
    _populate(d, "P2")
    assert _rows_for(d, "P1") == {"portfolio": 1, "positions": 1, "trades": 1, "groups": 1, "metrics": 1, "attribution": 1}
    delete_portfolio(d, "P1")
    assert _rows_for(d, "P1") == {"portfolio": 0, "positions": 0, "trades": 0, "groups": 0, "metrics": 0, "attribution": 0}
    # another portfolio's rows in every table are untouched
    assert _rows_for(d, "P2") == {"portfolio": 1, "positions": 1, "trades": 1, "groups": 1, "metrics": 1, "attribution": 1}


def test_recreated_portfolio_starts_empty(tmp_path) -> None:
    d = str(tmp_path)
    _populate(d, "P1")
    delete_portfolio(d, "P1")
    create_portfolio(d, "P1")
    assert list_trades(d, portfolio_name="P1").trades == []
    assert _rows_for(d, "P1") == {"portfolio": 1, "positions": 0, "trades": 0, "groups": 0, "metrics": 0, "attribution": 0}


# ── per-position add / edit / delete ─────────────────────────────────────────

from src.services.portfolios import add_position, delete_position, update_position
from src.services.schemas.portfolio import AddPositionRequest, UpdatePositionRequest


def _pos(d: str, name: str, ticker: str):
    return next((p for p in get_portfolio(d, name).positions if p.ticker == ticker), None)


def _add(d, portfolio, ticker, qty, cost, **kw):
    return add_position(d, portfolio, AddPositionRequest(ticker=ticker, quantity=qty, cost_basis_per_share=cost, **kw))


def test_add_position_blends_average_cost(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _seed_asset(d, "VTI")
    _add(d, "P", "VTI", 10, 100.0)
    detail = _add(d, "P", "VTI", 10, 200.0)
    p = next(x for x in detail.positions if x.ticker == "VTI")
    assert (p.quantity, p.cost_basis_per_share) == (20.0, 150.0)


def test_add_position_upper_cases_the_ticker(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _seed_asset(d, "AAPL", asset_type=AssetType.STOCK)
    _add(d, "P", "aapl", 2, 10.0)
    detail = _add(d, "P", "AAPL", 3, 10.0)
    assert [(p.ticker, p.quantity) for p in detail.positions] == [("AAPL", 5.0)]


def test_add_unknown_ticker_needs_name_and_type_and_writes_nothing(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _seed_asset(d, "VTI")
    before = _assets(d)
    with pytest.raises(ValueError, match="Unknown ticker NEWCO"):
        _add(d, "P", "NEWCO", 1, 1.0)
    with pytest.raises(ValueError, match="Unknown ticker NEWCO"):
        _add(d, "P", "NEWCO", 1, 1.0, name="New Co")  # a type is needed too
    assert _assets(d).equals(before) and get_portfolio(d, "P").positions == []


def test_add_unknown_ticker_with_name_and_type_creates_the_asset(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P")
    detail = _add(d, "P", "newco", 4, 25.0, name="New Co", asset_type="Stock", sector="Tech", currency="EUR")
    assert [p.ticker for p in detail.positions] == ["NEWCO"]
    row = _stored(d, "NEWCO")
    assert (row["name"], row["asset_type"], row["sector"], row["currency"]) == ("New Co", "Stock", "Tech", "EUR")


def test_add_unknown_ticker_with_invalid_asset_type_is_refused(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P")
    with pytest.raises(ValueError, match="Invalid asset_type"):
        _add(d, "P", "NEWCO", 1, 1.0, name="New Co", asset_type="Banana")
    assert get_portfolio(d, "P").positions == []


def test_add_known_ticker_leaves_its_asset_row_and_constituents_alone(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P")
    _seed_asset(d, "VTI", name="Vanguard Total", sector="Blend", income_rate=0.975, payment_frequency=4)
    _seed_asset(d, "MIX", asset_type=AssetType.FUND,
                constituents=[Constituent(ticker="VTI", weight=0.6), Constituent(ticker="BND", weight=0.4)])
    before = _assets(d)
    _add(d, "P", "VTI", 1, 1.0, name="Other", asset_type="Stock", sector="X")
    _add(d, "P", "MIX", 1, 1.0)
    assert _assets(d).equals(before)
    frame = pd.read_parquet(_get_db(d)._constituents_path())
    assert len(frame[frame["parent_ticker"] == "MIX"]) == 2


def test_update_position_changes_only_the_fields_sent(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _seed_asset(d, "VTI")
    _add(d, "P", "VTI", 10, 100.0)
    update_position(d, "P", "VTI", UpdatePositionRequest(quantity=12))
    assert (_pos(d, "P", "VTI").quantity, _pos(d, "P", "VTI").cost_basis_per_share) == (12.0, 100.0)
    update_position(d, "P", "vti", UpdatePositionRequest(cost_basis_per_share=90.0))
    assert (_pos(d, "P", "VTI").quantity, _pos(d, "P", "VTI").cost_basis_per_share) == (12.0, 90.0)


def test_update_position_leaves_assets_and_the_trade_ledger_alone(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P")
    record_trade(d, RecordTradeRequest(portfolio_name="P", ticker="VTI", side="BUY", quantity=5,
                                       trade_price=10.0, trade_date=date(2024, 1, 2)))
    assets_before, trades_before = _assets(d), list_trades(d, portfolio_name="P").trades
    update_position(d, "P", "VTI", UpdatePositionRequest(quantity=6, cost_basis_per_share=11.0))
    assert _assets(d).equals(assets_before)
    assert list_trades(d, portfolio_name="P").trades == trades_before


def test_update_and_delete_of_an_unheld_ticker_or_unknown_portfolio_are_not_found(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _seed_asset(d, "VTI")
    with pytest.raises(ValueError, match="does not exist"):
        update_position(d, "P", "VTI", UpdatePositionRequest(quantity=1))
    with pytest.raises(ValueError, match="does not exist"):
        delete_position(d, "P", "VTI")
    with pytest.raises(ValueError, match="does not exist"):
        update_position(d, "nope", "VTI", UpdatePositionRequest(quantity=1))
    with pytest.raises(ValueError, match="does not exist"):
        add_position(d, "nope", AddPositionRequest(ticker="VTI", quantity=1, cost_basis_per_share=1.0))


def test_delete_position_removes_only_that_row(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); create_portfolio(d, "Q")
    _seed_asset(d, "VTI"); _seed_asset(d, "BND")
    _add(d, "P", "VTI", 1, 1.0); _add(d, "P", "BND", 2, 2.0); _add(d, "Q", "VTI", 3, 3.0)
    detail = delete_position(d, "P", "vti")
    assert [p.ticker for p in detail.positions] == ["BND"]
    assert _pos(d, "Q", "VTI").quantity == 3.0
    assert "VTI" in set(_assets(d)["ticker"])  # the asset stays in the security master


def test_request_models_refuse_non_finite_and_non_positive_numbers() -> None:
    with pytest.raises(Exception):
        UpdatePositionRequest()                       # nothing to change
    for bad in (0, -1, float("nan"), float("inf")):
        with pytest.raises(Exception):
            UpdatePositionRequest(quantity=bad)
        with pytest.raises(Exception):
            AddPositionRequest(ticker="X", quantity=bad, cost_basis_per_share=1.0)
    for bad in (-1, float("nan"), float("inf")):
        with pytest.raises(Exception):
            UpdatePositionRequest(cost_basis_per_share=bad)


def test_csv_import_refuses_unsafe_tickers_and_writes_nothing(tmp_path) -> None:
    """A stored ticker of '..' made DELETE /portfolios/P/positions/.. resolve to
    DELETE /portfolios/P in a browser, so the import must not store one."""
    data_dir = str(tmp_path)
    header = _SAMPLE_CSV.splitlines()[0]
    for bad in ("..", ".", "a/b", "../x", "A B"):
        with pytest.raises(ValueError, match="Invalid ticker"):
            load_portfolio_from_csv(data_dir, "Bad", header + f"\n{bad},Bad Co,Stock,10,50.0,USD,Tech\n")
    assert list_portfolio_names(data_dir) == []
    assert _get_db(data_dir).get_all_assets().empty


def test_csv_import_accepts_the_sample_with_dotted_tickers(tmp_path) -> None:
    header = _SAMPLE_CSV.splitlines()[0]
    detail = load_portfolio_from_csv(str(tmp_path), "Dots", header + "\nBF.B,Brown-Forman,Stock,3,120.0,USD,Staples\n")
    assert [p.ticker for p in detail.positions] == ["BF.B"]


# ── review fixes: a failed delete, and lower-case stored tickers ─────────────


def test_a_delete_that_fails_partway_can_be_retried_and_leaves_no_ghost(tmp_path, monkeypatch) -> None:
    """The portfolio row goes last, so a failure while removing its trades leaves
    the portfolio in place (the retry finds it) rather than orphaning its trades
    for a later portfolio of the same name to inherit."""
    d = str(tmp_path)
    _populate(d, "P")
    real = pd.DataFrame.to_parquet
    boom = {"armed": True}

    def flaky(self, path, *a, **kw):
        if boom["armed"] and str(path).endswith("trades.parquet"):
            raise OSError("disk full")
        return real(self, path, *a, **kw)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", flaky)
    with pytest.raises(OSError):
        delete_portfolio(d, "P")
    assert "P" in list_portfolio_names(d)          # still there: the delete can be retried
    boom["armed"] = False
    delete_portfolio(d, "P")                        # the retry works
    create_portfolio(d, "P")
    assert _rows_for(d, "P")["trades"] == 0         # nothing inherited


def test_csv_import_upper_cases_tickers(tmp_path) -> None:
    d = str(tmp_path)
    header = _SAMPLE_CSV.splitlines()[0]
    detail = load_portfolio_from_csv(d, "Lower", header + "\naapl,Apple,Stock,2,100.0,USD,Tech\n")
    assert [p.ticker for p in detail.positions] == ["AAPL"]
    assert list(_get_db(d).get_all_assets()["ticker"]) == ["AAPL"]


def _legacy_lowercase(d: str) -> None:
    """A ticker stored in lower case, as an older CSV import could leave it."""
    _get_db(d).add_asset(Asset(ticker="aapl", name="Apple", asset_type=AssetType.STOCK))


def test_add_position_finds_a_lower_case_stored_asset(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _legacy_lowercase(d)
    detail = _add(d, "P", "AAPL", 2, 10.0)           # no name or type needed: it is known
    assert [p.ticker for p in detail.positions] == ["aapl"]
    assert list(_get_db(d).get_all_assets()["ticker"]) == ["aapl"]   # no duplicate asset


def test_put_positions_finds_a_lower_case_stored_asset(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _legacy_lowercase(d)
    detail = update_positions(d, "P", [PositionInput(ticker="AAPL", quantity=3, cost_basis_per_share=5.0)])
    assert [p.ticker for p in detail.positions] == ["aapl"]


def test_put_positions_refuses_the_same_ticker_twice(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "P"); _seed_asset(d, "VTI")
    with pytest.raises(ValueError, match="more than once"):
        update_positions(d, "P", [PositionInput(ticker="VTI", quantity=1, cost_basis_per_share=1.0),
                                  PositionInput(ticker="vti", quantity=2, cost_basis_per_share=1.0)])


# ── CSV re-import must not wipe what a CSV cannot express ────────────────────
# The CSV has no income columns, so a re-import used to reset income_rate and
# payment_frequency to defaults and drop a fund's constituents.

_FUND_CSV_HEAD = "Ticker,Name,Type,Quantity,CostBasis,Currency,Sector"


def _seed_curated(d: str) -> None:
    db = _get_db(d)
    db.add_asset(Asset(ticker="VTI", name="Vanguard Total", asset_type=AssetType.ETF, sector="Blend",
                       income_rate=0.975, payment_frequency=4))
    db.add_asset(Asset(ticker="MIX", name="Mix Fund", asset_type=AssetType.FUND, sector="Blend",
                       constituents=[Constituent(ticker="VTI", weight=0.6), Constituent(ticker="BND", weight=0.4)]))


def test_get_asset_returns_the_stored_asset_with_constituents(tmp_path) -> None:
    d = str(tmp_path); _seed_curated(d)
    db = _get_db(d)
    vti = db.get_asset("VTI")
    assert (vti.name, vti.income_rate, vti.payment_frequency, vti.constituents) == ("Vanguard Total", 0.975, 4, [])
    mix = db.get_asset("MIX")
    assert [(c.ticker, c.weight) for c in mix.constituents] == [("VTI", 0.6), ("BND", 0.4)]
    assert db.get_asset("NOPE") is None


def test_csv_reimport_keeps_income_rate_frequency_and_constituents(tmp_path) -> None:
    d = str(tmp_path); _seed_curated(d)
    csv = _FUND_CSV_HEAD + "\nVTI,Vanguard Total,ETF,10,1000,USD,Blend\nMIX,Mix Fund,Fund,5,500,USD,Blend\n"
    load_portfolio_from_csv(d, "P", csv)
    db = _get_db(d)
    vti = db.get_asset("VTI")
    assert (vti.income_rate, vti.payment_frequency) == (0.975, 4)
    assert [(c.ticker, c.weight) for c in db.get_asset("MIX").constituents] == [("VTI", 0.6), ("BND", 0.4)]


def test_csv_reimport_still_updates_the_columns_the_csv_carries(tmp_path) -> None:
    d = str(tmp_path); _seed_curated(d)
    csv = _FUND_CSV_HEAD + "\nVTI,Vanguard Total Market,ETF,10,1000,EUR,Equity\n"
    load_portfolio_from_csv(d, "P", csv)
    vti = _get_db(d).get_asset("VTI")
    assert (vti.name, vti.currency, vti.sector) == ("Vanguard Total Market", "EUR", "Equity")
    assert (vti.income_rate, vti.payment_frequency) == (0.975, 4)


def test_csv_that_supplies_constituents_replaces_them(tmp_path) -> None:
    d = str(tmp_path); _seed_curated(d)
    csv = ("Ticker,Name,Type,Quantity,CostBasis,Currency,Sector,ConstituentTickers,ConstituentWeights\n"
           'MIX,Mix Fund,Fund,5,500,USD,Blend,"AAA,BBB","0.5,0.5"\n')
    load_portfolio_from_csv(d, "P", csv)
    assert [(c.ticker, c.weight) for c in _get_db(d).get_asset("MIX").constituents] == [("AAA", 0.5), ("BBB", 0.5)]


def test_csv_import_of_a_new_ticker_gets_the_defaults(tmp_path) -> None:
    d = str(tmp_path)
    load_portfolio_from_csv(d, "P", _FUND_CSV_HEAD + "\nNEWCO,New Co,Stock,1,10,USD,Tech\n")
    new = _get_db(d).get_asset("NEWCO")
    assert (new.income_rate, new.payment_frequency, new.constituents) == (0.0, 1, [])


# ── deferred minors: non-finite and vanishing numbers, look-alike names ──────

from pydantic import ValidationError as _VE


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan"), 1e999])
def test_put_position_input_refuses_non_finite_numbers(bad) -> None:
    with pytest.raises(_VE):
        PositionInput(ticker="VTI", quantity=bad, cost_basis_per_share=1.0)
    with pytest.raises(_VE):
        PositionInput(ticker="VTI", quantity=1.0, cost_basis_per_share=bad)


@pytest.mark.parametrize("tiny", [1e-8, 1e-9, 1e-12])
def test_quantities_at_or_below_the_storage_floor_are_refused(tiny) -> None:
    """set_position drops a row at 1e-8 or less, so accepting one would answer 200/201
    and keep nothing (or delete the position on an edit)."""
    with pytest.raises(_VE):
        AddPositionRequest(ticker="VTI", quantity=tiny, cost_basis_per_share=1.0)
    with pytest.raises(_VE):
        UpdatePositionRequest(quantity=tiny)
    with pytest.raises(_VE):
        PositionInput(ticker="VTI", quantity=tiny, cost_basis_per_share=1.0)


def test_a_small_but_storable_quantity_is_accepted() -> None:
    assert AddPositionRequest(ticker="VTI", quantity=1e-6, cost_basis_per_share=1.0).quantity == 1e-6


@pytest.mark.parametrize("name", ["Tech\u200b", "a\u202eb", "a\u200fb", "a\u2028b", "\ufeffx", "x\u2060y", "a\u2066b"])
def test_invisible_and_direction_override_characters_in_names_are_refused(tmp_path, name) -> None:
    with pytest.raises(ValueError, match="invisible"):
        create_portfolio(str(tmp_path), name)


def test_composed_and_decomposed_accents_are_one_name(tmp_path) -> None:
    d = str(tmp_path)
    created = create_portfolio(d, "Caf\u00e9")                      # precomposed é
    assert created.name == "Caf\u00e9"
    with pytest.raises(ValueError, match="already exists"):
        create_portfolio(d, "Cafe\u0301")                             # e + combining acute
    assert create_portfolio(d, "Cafe\u0301 2").name == "Caf\u00e9 2"   # stored composed


def test_legitimate_joiners_and_emoji_in_names_still_work(tmp_path) -> None:
    # ZWJ joins emoji sequences; it is not the invisible-text trick the rule targets.
    assert create_portfolio(str(tmp_path), "Team \U0001F469\u200d\U0001F4BB").name.startswith("Team")


# ── look-alike names: one name per case-folded, normalised spelling ───────────

@pytest.mark.parametrize("first,second", [
    ("Tech", "tech"), ("Tech", "TECH"), ("tech", "Tech"),
    ("Caf\u00e9", "CAF\u00c9"),            # accent plus case
    ("Stra\u00dfe", "STRASSE"),            # casefold, not lower: ß == ss
])
def test_create_refuses_a_name_that_differs_only_by_case(tmp_path, first, second) -> None:
    d = str(tmp_path)
    create_portfolio(d, first)
    with pytest.raises(ValueError, match="already exists") as exc:
        create_portfolio(d, second)
    assert first in str(exc.value)          # names the spelling that is stored, so the user can use it
    assert list_portfolio_names(d) == [first]


def test_the_exact_same_name_is_still_a_plain_duplicate(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "Tech")
    with pytest.raises(ValueError, match="already exists"):
        create_portfolio(d, "Tech")


def test_different_names_that_merely_resemble_each_other_are_allowed(tmp_path) -> None:
    d = str(tmp_path)
    for n in ("Tech", "Tech 2", "Techs", "Tech-Growth"):
        create_portfolio(d, n)
    assert len(list_portfolio_names(d)) == 4


_ONE_ROW = "Ticker,Name,Type,Quantity,CostBasis,Currency,Sector\nVTI,Vanguard,ETF,1,10,USD,Blend\n"


def test_csv_import_refuses_a_look_alike_of_an_existing_portfolio(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "Tech")
    with pytest.raises(ValueError, match="already exists") as exc:
        load_portfolio_from_csv(d, "tech", _ONE_ROW)
    assert "Tech" in str(exc.value)
    assert list_portfolio_names(d) == ["Tech"]          # no second portfolio
    assert get_portfolio(d, "Tech").positions == []                   # and nothing replaced


def test_csv_import_into_the_exact_stored_name_still_replaces(tmp_path) -> None:
    d = str(tmp_path); create_portfolio(d, "Tech")
    assert len(load_portfolio_from_csv(d, "Tech", _ONE_ROW).positions) == 1
    assert len(load_portfolio_from_csv(d, "Tech", _ONE_ROW).positions) == 1   # re-import is fine


def test_csv_import_of_a_new_name_still_creates(tmp_path) -> None:
    assert load_portfolio_from_csv(str(tmp_path), "Fresh", _ONE_ROW).name == "Fresh"
