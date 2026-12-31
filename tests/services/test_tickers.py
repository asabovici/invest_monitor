"""Tickers become file names under <data_dir>/prices; they must never escape it."""

import datetime as dt
import os

import pandas as pd
import pytest
from pydantic import ValidationError

from src.api.rate_limit import _is_limited
from src.services import dashboard, risk
from src.services.schemas.portfolio import PositionInput
from src.services.schemas.trade import RecordTradeRequest
from src.services.tickers import price_path

TRAVERSAL = ["../x", "..\\x", "/etc/passwd", "a/b", "", " ", "x" * 33, "a\x00b"]


@pytest.mark.parametrize("ticker", TRAVERSAL)
def test_price_path_rejects_unsafe_tickers(tmp_path, ticker):
    assert price_path(str(tmp_path), ticker) is None


@pytest.mark.parametrize("ticker", ["AAPL", "BRK-B", "^GSPC", "EURUSD=X", "TSY_475_20431115", "BF.B"])
def test_price_path_accepts_real_ticker_forms(tmp_path, ticker):
    path = price_path(str(tmp_path), ticker)
    assert path == os.path.join(str(tmp_path), "prices", f"{ticker}.parquet")


def _outside_parquet(tmp_path):
    """A parquet file one level above the data dir, shaped like a price file."""
    data_dir = tmp_path / "data"
    (data_dir / "prices").mkdir(parents=True)
    idx = pd.date_range("2024-01-01", periods=40)
    pd.DataFrame({"price": range(100, 140)}, index=idx).to_parquet(data_dir / "prices" / ".." / ".." / "outside.parquet")
    return str(data_dir)


def test_dashboard_does_not_read_outside_the_prices_dir(tmp_path):
    data_dir = _outside_parquet(tmp_path)
    assert dashboard._price_history(data_dir, "../../outside") is None


def test_risk_does_not_read_outside_the_prices_dir(tmp_path):
    data_dir = _outside_parquet(tmp_path)
    frame, _ = risk._daily_returns(data_dir, ["../../outside"])
    assert frame.empty


def test_trade_request_rejects_path_like_ticker():
    base = dict(portfolio_name="P", side="BUY", quantity=1, trade_price=1, trade_date=dt.date(2024, 1, 2))
    with pytest.raises(ValidationError):
        RecordTradeRequest(ticker="../../x", **base)
    assert RecordTradeRequest(ticker="BRK-B", **base).ticker == "BRK-B"


def test_position_input_rejects_path_like_ticker():
    with pytest.raises(ValidationError):
        PositionInput(ticker="../x", quantity=1, cost_basis_per_share=1)


def test_risk_endpoint_is_rate_limited():
    """/risk runs up to 60 years x 20,000 simulations; it must share the long-running budget."""
    assert _is_limited("/risk")


# ── dot-only names are path segments, not names ──────────────────────────────
# A browser resolves `.` and `..` in a URL before sending it, so
# DELETE /portfolios/P/positions/.. reaches the server as DELETE /portfolios/P
# and would delete the whole portfolio.

from src.services.portfolios import create_portfolio
from src.services.schemas.asset import CreateAssetRequest
from src.services.schemas.portfolio import AddPositionRequest


@pytest.mark.parametrize("dots", [".", "..", "..."])
def test_dot_only_tickers_are_refused_everywhere(tmp_path, dots):
    with pytest.raises(ValidationError):
        AddPositionRequest(ticker=dots, quantity=1, cost_basis_per_share=1)
    with pytest.raises(ValidationError):
        CreateAssetRequest(ticker=dots, name="n", asset_type="Stock")
    with pytest.raises(ValidationError):
        RecordTradeRequest(portfolio_name="P", ticker=dots, side="BUY", quantity=1,
                           trade_price=1, trade_date=dt.date(2024, 1, 2))
    assert price_path(str(tmp_path), dots) is None


@pytest.mark.parametrize("ticker", ["A.B", ".A", "A.", "BF.B", "..A", "A.."])
def test_tickers_with_dots_among_other_characters_still_work(tmp_path, ticker):
    assert AddPositionRequest(ticker=ticker, quantity=1, cost_basis_per_share=1).ticker == ticker
    assert price_path(str(tmp_path), ticker) is not None


@pytest.mark.parametrize("name", [".", "..", " .. "])
def test_dot_only_portfolio_names_are_refused(tmp_path, name):
    with pytest.raises(ValueError, match="cannot be . or .."):
        create_portfolio(str(tmp_path), name)


def test_a_name_with_dots_among_other_characters_is_fine(tmp_path):
    assert create_portfolio(str(tmp_path), "v1..2").name == "v1..2"
