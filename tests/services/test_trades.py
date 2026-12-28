"""Tests for src/services/trades.py."""

from datetime import date

import pytest

from src.services.portfolios import create_portfolio
from src.services.schemas.trade import RecordTradeRequest
from src.services.trades import list_trades, record_trade


@pytest.fixture
def data_dir(tmp_path) -> str:
    d = str(tmp_path)
    create_portfolio(d, "P1")
    return d


def test_list_trades_empty(data_dir: str) -> None:
    assert list_trades(data_dir).trades == []
    assert list_trades(data_dir, portfolio_name="P1").trades == []


def test_record_trade_persists_and_returns_list(data_dir: str) -> None:
    result = record_trade(data_dir, RecordTradeRequest(
        portfolio_name="P1", ticker="AAPL", side="BUY",
        quantity=10, trade_price=150, trade_date=date(2026, 5, 1),
    ))
    assert len(result.trades) == 1
    t = result.trades[0]
    assert t.ticker == "AAPL"
    assert t.quantity == 10
    assert t.side == "BUY"


def test_record_trade_unknown_portfolio_raises(data_dir: str) -> None:
    with pytest.raises(ValueError, match="not found"):
        record_trade(data_dir, RecordTradeRequest(
            portfolio_name="no-such", ticker="AAPL", side="BUY",
            quantity=1, trade_price=1, trade_date=date(2026, 5, 1),
        ))


def test_list_trades_unknown_portfolio_raises(data_dir: str) -> None:
    with pytest.raises(ValueError, match="not found"):
        list_trades(data_dir, portfolio_name="no-such")


def test_record_trade_invalid_side_caught_by_schema() -> None:
    with pytest.raises(Exception):  # pydantic ValidationError
        RecordTradeRequest(
            portfolio_name="P1", ticker="AAPL", side="HOLD",
            quantity=1, trade_price=1, trade_date=date(2026, 5, 1),
        )


def test_record_trade_negative_quantity_caught_by_schema() -> None:
    with pytest.raises(Exception):
        RecordTradeRequest(
            portfolio_name="P1", ticker="AAPL", side="BUY",
            quantity=-1, trade_price=1, trade_date=date(2026, 5, 1),
        )


# ── Ordering and guards (plan 2, task 1) ─────────────────────────────────────

import pandas as pd

from src.services._db import _get_db


def _buy(d, ticker, qty, price, on, side="BUY", portfolio="P1"):
    return record_trade(d, RecordTradeRequest(
        portfolio_name=portfolio, ticker=ticker, side=side,
        quantity=qty, trade_price=price, trade_date=on,
    ))


def _positions(d) -> pd.DataFrame:
    db = _get_db(d)
    return pd.read_parquet(db._positions_path())


def _position(d, ticker):
    df = _positions(d)
    row = df[(df["portfolio_name"] == "P1") & (df["ticker"] == ticker)]
    return None if row.empty else (float(row["quantity"].iloc[0]), float(row["cost_basis"].iloc[0]))


def _ledger_len(d) -> int:
    return len(list_trades(d, portfolio_name="P1").trades)


def test_backdated_buy_is_applied_in_date_order(data_dir: str) -> None:
    """A sell sits between two buys, so arrival order and date order disagree."""
    _buy(data_dir, "AAPL", 10, 100, date(2024, 1, 1))
    _buy(data_dir, "AAPL", 5, 100, date(2024, 2, 1), side="SELL")
    _buy(data_dir, "AAPL", 10, 50, date(2024, 1, 15))  # arrives last, dated before the sell
    # Date order: 10@100 -> +10@50 = 20@75 -> sell 5 = 15@75.
    # Arrival order would give 15@66.67.
    assert _position(data_dir, "AAPL") == (15.0, 75.0)


def test_backdated_sell_before_the_buy_is_rejected(data_dir: str) -> None:
    _buy(data_dir, "AAPL", 10, 100, date(2024, 3, 1))
    with pytest.raises(ValueError, match="cannot sell"):
        _buy(data_dir, "AAPL", 5, 100, date(2024, 1, 1), side="SELL")
    assert _ledger_len(data_dir) == 1
    assert _position(data_dir, "AAPL") == (10.0, 100.0)


def test_same_day_trades_follow_trade_id(data_dir: str) -> None:
    day = date(2024, 2, 1)
    _buy(data_dir, "AAPL", 10, 100, day)
    _buy(data_dir, "AAPL", 10, 100, day, side="SELL")
    assert _position(data_dir, "AAPL") is None
    with pytest.raises(ValueError, match="cannot sell"):
        _buy(data_dir, "MSFT", 10, 100, day, side="SELL")  # SELL first on the day


def test_oversell_is_rejected_and_nothing_is_written(data_dir: str) -> None:
    _buy(data_dir, "AAPL", 5, 100, date(2024, 2, 1))
    with pytest.raises(ValueError, match="cannot sell"):
        _buy(data_dir, "AAPL", 6, 100, date(2024, 2, 2), side="SELL")
    assert _ledger_len(data_dir) == 1
    assert _position(data_dir, "AAPL") == (5.0, 100.0)


def test_sell_of_an_unheld_ticker_is_rejected(data_dir: str) -> None:
    with pytest.raises(ValueError, match="cannot sell"):
        _buy(data_dir, "AAPL", 1, 100, date(2024, 2, 1), side="SELL")
    assert _ledger_len(data_dir) == 0


def test_backdating_over_an_opening_balance_is_rejected(data_dir: str) -> None:
    _get_db(data_dir).update_positions_direct(
        "P1", [{"ticker": "AAPL", "quantity": 10, "cost_basis": 100}])
    _buy(data_dir, "AAPL", 10, 200, date(2024, 3, 1))   # in order: blends
    with pytest.raises(ValueError, match="opening balance"):
        _buy(data_dir, "AAPL", 5, 90, date(2024, 1, 1))  # back-dated
    assert _ledger_len(data_dir) == 1
    assert _position(data_dir, "AAPL") == (20.0, 150.0)


def test_in_order_trade_on_an_opening_balance_still_blends(data_dir: str) -> None:
    _get_db(data_dir).update_positions_direct(
        "P1", [{"ticker": "AAPL", "quantity": 10, "cost_basis": 100}])
    _buy(data_dir, "AAPL", 10, 200, date(2024, 3, 1))
    assert _position(data_dir, "AAPL") == (20.0, 150.0)


# ── Tickers and the security master (plan 2, task 2) ─────────────────────────

from src.models import Asset, AssetType


def _asset_type(d, ticker):
    assets = _get_db(d).get_all_assets()
    row = assets[assets["ticker"] == ticker]
    return None if row.empty else str(row["asset_type"].iloc[0])


def test_unknown_ticker_is_added_to_the_security_master_as_stock(data_dir: str) -> None:
    _buy(data_dir, "NEWCO", 1, 10, date(2024, 1, 2))
    assert _asset_type(data_dir, "NEWCO") == "Stock"


def test_known_ticker_keeps_its_asset_type(data_dir: str) -> None:
    _get_db(data_dir).add_asset(Asset(ticker="VTI", name="Vanguard Total", asset_type=AssetType.ETF))
    _buy(data_dir, "VTI", 1, 10, date(2024, 1, 2))
    assert _asset_type(data_dir, "VTI") == "ETF"


def test_lowercase_ticker_is_the_same_position(data_dir: str) -> None:
    _buy(data_dir, "AAPL", 10, 100, date(2024, 1, 2))
    _buy(data_dir, "aapl", 10, 100, date(2024, 1, 3))
    assert _position(data_dir, "AAPL") == (20.0, 100.0)
    assert len(_positions(data_dir)) == 1
    assert {t.ticker for t in list_trades(data_dir).trades} == {"AAPL"}


def test_rejected_trade_does_not_add_the_asset(data_dir: str) -> None:
    with pytest.raises(ValueError, match="cannot sell"):
        _buy(data_dir, "ZZZZ", 1, 10, date(2024, 1, 2), side="SELL")
    assert _asset_type(data_dir, "ZZZZ") is None


# ── Final-review fixes ───────────────────────────────────────────────────────

from datetime import timedelta


def test_backdating_after_an_opening_balance_was_sold_through_is_rejected(data_dir: str) -> None:
    """Opening 10, SELL 10, BUY 3: replaying the ledger alone goes negative, which
    is proof an opening balance existed. A back-dated BUY must not be accepted
    and erase it (it used to give 13 instead of 23)."""
    _get_db(data_dir).update_positions_direct(
        "P1", [{"ticker": "AAPL", "quantity": 10, "cost_basis": 100}])
    _buy(data_dir, "AAPL", 10, 100, date(2024, 3, 1), side="SELL")
    _buy(data_dir, "AAPL", 3, 100, date(2024, 4, 1))
    assert _position(data_dir, "AAPL") == (3.0, 100.0)
    with pytest.raises(ValueError, match="opening balance"):
        _buy(data_dir, "AAPL", 20, 100, date(2024, 1, 1))
    assert _ledger_len(data_dir) == 2
    assert _position(data_dir, "AAPL") == (3.0, 100.0)


def test_backdating_over_an_edited_cost_basis_is_rejected(data_dir: str) -> None:
    """A cost basis edited outside the ledger must not be silently replaced by a replay."""
    _buy(data_dir, "AAPL", 10, 100, date(2024, 3, 1))
    _get_db(data_dir).update_positions_direct(
        "P1", [{"ticker": "AAPL", "quantity": 10, "cost_basis": 42}])
    with pytest.raises(ValueError, match="outside the ledger"):
        _buy(data_dir, "AAPL", 1, 100, date(2024, 1, 1))
    assert _ledger_len(data_dir) == 1
    assert _position(data_dir, "AAPL") == (10.0, 42.0)


def test_future_dated_trade_is_rejected(data_dir: str) -> None:
    """A mistyped far-future date would make every later real trade 'back-dated'."""
    with pytest.raises(ValueError, match="in the future"):
        _buy(data_dir, "AAPL", 1, 100, date.today() + timedelta(days=30))
    assert _ledger_len(data_dir) == 0


def test_tomorrow_is_allowed_for_timezones(data_dir: str) -> None:
    _buy(data_dir, "AAPL", 1, 100, date.today() + timedelta(days=1))
    assert _ledger_len(data_dir) == 1


def test_backdating_on_a_ticker_sold_flat_is_allowed(data_dir: str) -> None:
    """A position sold to zero is stored as nothing, but its replay still carries the
    old average cost; that must not read as an 'edit outside the ledger'."""
    _buy(data_dir, "AAPL", 10, 100, date(2024, 3, 1))
    _buy(data_dir, "AAPL", 10, 100, date(2024, 4, 1), side="SELL")
    assert _position(data_dir, "AAPL") is None
    _buy(data_dir, "AAPL", 5, 50, date(2024, 1, 1))  # back-dated, before both trades
    qty, cost = _position(data_dir, "AAPL")
    assert qty == 5.0
    assert round(cost, 4) == round((5 * 50 + 10 * 100) / 15, 4)  # 83.3333, sell keeps average
