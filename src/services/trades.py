"""Trades service: ledger reads + recording new trades.

Slice 6 of the API refactor — see API_REFACTOR_PLAN.md §5. The trade
ledger is append-only; positions are derived by ``Database.record_trade``
applying average-cost blending on BUY and FIFO-style reduction on SELL.
"""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from src.models import Asset, AssetType
from src.services._db import _get_db
from src.services.schemas.trade import RecordTradeRequest, TradeList, TradeRow


# ── Reads ────────────────────────────────────────────────────────────────────


def list_trades(data_dir: str, portfolio_name: str | None = None) -> TradeList:
    """All trades, optionally filtered by portfolio. Newest first.

    Raises ``ValueError`` if ``portfolio_name`` is given but missing.
    """
    db = _get_db(data_dir)
    if portfolio_name is not None and portfolio_name not in db.list_portfolios():
        raise ValueError(f"Portfolio {portfolio_name!r} not found.")
    df = db.list_trades(portfolio_name=portfolio_name)
    rows = [_row_to_schema(r) for _, r in df.iterrows()] if not df.empty else []
    return TradeList(trades=rows)


def _row_to_schema(row) -> TradeRow:
    return TradeRow(
        trade_id=int(row["trade_id"]),
        portfolio_name=str(row["portfolio_name"]),
        ticker=str(row["ticker"]),
        side=str(row["side"]),  # type: ignore[arg-type]  # Literal validated by pydantic
        quantity=float(row["quantity"]),
        trade_price=float(row["trade_price"]),
        trade_date=pd.Timestamp(row["trade_date"]).date(),
    )


# ── Writes ───────────────────────────────────────────────────────────────────


def record_trade(data_dir: str, body: RecordTradeRequest) -> TradeList:
    """Append a trade to the ledger and apply it to positions.

    Returns the updated trade list for ``body.portfolio_name`` so callers
    can refresh their view in a single round-trip.

    Raises:
        ValueError: portfolio not found, a SELL larger than the quantity held,
            or a back-dated trade over an opening balance (see
            ``Database.record_trade``).
    """
    db = _get_db(data_dir)
    if body.portfolio_name not in db.list_portfolios():
        raise ValueError(f"Portfolio {body.portfolio_name!r} not found.")
    # A mistyped far-future date would make every later real trade "back-dated"
    # and so refused. One day of slack covers a client ahead of the server's date.
    if body.trade_date > date.today() + timedelta(days=1):
        raise ValueError(
            f"trade date {body.trade_date.isoformat()} is in the future; "
            "enter the date the trade happened"
        )
    ticker = body.ticker.upper()  # 'aapl' and 'AAPL' are one security
    db.record_trade(
        portfolio_name=body.portfolio_name,
        ticker=ticker,
        side=body.side,
        quantity=float(body.quantity),
        trade_price=float(body.trade_price),
        trade_date=body.trade_date.isoformat(),
    )
    # Only after the trade was accepted, so a rejected one leaves no stray asset.
    _ensure_asset(db, ticker)
    return list_trades(data_dir, portfolio_name=body.portfolio_name)


def _ensure_asset(db, ticker: str) -> None:
    """Add an unknown ticker to the security master as a Stock (the default)."""
    assets = db.get_all_assets()
    if assets.empty or ticker not in assets["ticker"].values:
        db.add_asset(Asset(ticker=ticker, name=ticker, asset_type=AssetType.STOCK))


__all__ = ["list_trades", "record_trade"]
