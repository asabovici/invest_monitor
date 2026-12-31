"""Prices service: latest, history, and yfinance-driven collection.

Slice 3 of the API refactor — see API_REFACTOR_PLAN.md §5.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Iterable

import pandas as pd

if TYPE_CHECKING:
    from src.database import Database

from src.services.schemas.price import (
    CollectionResult,
    LatestPriceResponse,
    PriceHistory,
    PriceReturns,
)
from src.services._db import _get_db


# ── Reads ──────────────────────────────────────────────────────────────────────


def get_latest_prices(data_dir: str, tickers: Iterable[str]) -> LatestPriceResponse:
    """Return the latest stored close price for each ticker.

    Tickers with no price history map to ``None`` (so a missing series can
    be distinguished from a real zero). Cash / CD synthetic prices (1.0)
    are surfaced as 1.0 — they're considered "data" by the data layer.
    """
    tickers = list(tickers)
    if not tickers:
        return LatestPriceResponse(prices={})

    df = _get_db(data_dir).get_historical_prices(tickers)
    latest: dict[str, float | None] = {}
    for t in tickers:
        if df.empty or t not in df.columns:
            latest[t] = None
            continue
        series = df[t].dropna()
        latest[t] = float(series.iloc[-1]) if not series.empty else None
    return LatestPriceResponse(prices=latest)


def get_price_history(
    data_dir: str,
    tickers: Iterable[str],
    start: date | str | None = None,
) -> PriceHistory:
    """Aligned-date price history for ``tickers``.

    ``start`` accepts a ``date`` or ISO-format string. Missing samples
    become ``None`` so the response is rebuildable into a DataFrame
    without re-aligning indexes.
    """
    tickers = list(tickers)
    start_str = start.isoformat() if isinstance(start, date) else start

    df = _get_db(data_dir).get_historical_prices(tickers, start_date=start_str)
    if df.empty:
        return PriceHistory(tickers=tickers, dates=[], prices={t: [] for t in tickers})

    # Normalise to date (drop time-of-day) and ensure ascending order.
    df = df.sort_index()
    dates = [d.date() if hasattr(d, "date") else pd.to_datetime(d).date() for d in df.index]
    prices: dict[str, list[float | None]] = {}
    for t in tickers:
        if t in df.columns:
            prices[t] = [None if pd.isna(v) else float(v) for v in df[t].tolist()]
        else:
            prices[t] = [None] * len(dates)
    return PriceHistory(tickers=tickers, dates=dates, prices=prices)


MAX_RETURN_TICKERS = 20


def _none_list(s: pd.Series) -> list[float | None]:
    return [None if pd.isna(v) else float(v) for v in s.tolist()]


def get_price_returns(
    data_dir: str,
    tickers: Iterable[str],
    start: date | str | None = None,
) -> PriceReturns:
    """Prices, daily returns and cumulative returns for up to 20 tickers.

    Reads each ticker's price file directly: ``Database.get_historical_prices``
    fills a ticker with no file with a constant 1.0, which would show as a flat
    line instead of being reported in ``missing``.

    Raises:
        ValueError: more than 20 tickers, or an invalid ticker.
    """
    import os

    from src.services.tickers import is_valid_ticker, price_path

    tickers = list(tickers)
    if len(tickers) > MAX_RETURN_TICKERS:
        raise ValueError(f"At most {MAX_RETURN_TICKERS} tickers per request.")
    bad = [t for t in tickers if not is_valid_ticker(t)]
    if bad:
        raise ValueError(f"Invalid ticker(s): {', '.join(bad)}")
    start_ts = pd.Timestamp(start) if start else None

    series: dict[str, pd.Series] = {}
    for t in tickers:
        path = price_path(data_dir, t)
        if path is None or not os.path.exists(path):
            continue
        s = pd.read_parquet(path)["price"].dropna()
        s.index = pd.to_datetime(s.index).normalize()
        s = s[~s.index.duplicated(keep="last")].sort_index()
        if start_ts is not None:
            s = s[s.index >= start_ts]
        if not s.empty:
            series[t] = s

    missing = [t for t in tickers if t not in series]
    if not series:
        empty: dict[str, list[float | None]] = {t: [] for t in tickers}
        return PriceReturns(
            tickers=tickers, dates=[], prices=empty, daily_returns=dict(empty),
            cumulative_returns=dict(empty), missing=missing,
        )

    index = sorted(set().union(*(s.index for s in series.values())))
    prices: dict[str, list[float | None]] = {}
    daily: dict[str, list[float | None]] = {}
    cumulative: dict[str, list[float | None]] = {}
    for t in tickers:
        s = series.get(t)
        if s is None:
            prices[t] = daily[t] = cumulative[t] = [None] * len(index)
            continue
        # Changes between stored prices, then put back on the shared axis, so a
        # day the ticker has no price is None rather than a 0% move.
        prices[t] = _none_list(s.reindex(index))
        daily[t] = _none_list(s.pct_change().reindex(index))
        cumulative[t] = _none_list((s / s.iloc[0] - 1.0).reindex(index))

    return PriceReturns(
        tickers=tickers,
        dates=[d.date() for d in index],
        prices=prices,
        daily_returns=daily,
        cumulative_returns=cumulative,
        missing=missing,
    )


def price_history_to_dataframe(history: PriceHistory) -> pd.DataFrame:
    """Reconstruct a ``DataFrame`` (date index, ticker columns) from a ``PriceHistory``.

    For in-process callers (Streamlit) that still want a DataFrame.
    Out-of-process clients should consume the JSON shape directly.
    """
    if not history.dates:
        return pd.DataFrame(columns=history.tickers)
    idx = pd.DatetimeIndex(history.dates)
    return pd.DataFrame(history.prices, index=idx)


# ── Writes ─────────────────────────────────────────────────────────────────────


def collect_prices(
    data_dir: str,
    period: str = "1y",
    portfolio_name: str | None = None,
    tickers: list[str] | None = None,
) -> CollectionResult:
    """Fetch prices via yfinance and save to the database.

    Source-of-tickers resolution order (first match wins):

    1. Explicit ``tickers`` list — used by admin flows like
       ``invest-monitor benchmarks fetch`` that need to pull a fixed list
       (the benchmark proxy ETFs) without involving a saved portfolio.
    2. ``portfolio_name`` — that portfolio's tickers only.
    3. Otherwise — every asset in the assets table.

    Failures (yfinance error, empty response) land in ``tickers_failed``
    rather than raising — bulk collection should not abort on one bad
    ticker.
    """
    db = _get_db(data_dir)
    if tickers is not None:
        resolved = [t for t in tickers if t]
    elif portfolio_name:
        portfolio = db.get_portfolio(portfolio_name)  # raises ValueError if missing
        resolved = [pos.asset.ticker for pos in portfolio.positions]
    else:
        resolved = db.get_all_tickers()

    if not resolved:
        return CollectionResult(tickers_collected=[], tickers_failed={})

    return _collect_for_tickers(db, resolved, period)


def _collect_for_tickers(db: Database, tickers: list[str], period: str) -> CollectionResult:
    """Per-ticker fetch + save, gathering errors instead of aborting."""
    import yfinance as yf

    collected: list[str] = []
    failed: dict[str, str] = {}
    for ticker in tickers:
        try:
            data = yf.download(ticker, period=period, progress=False)
        except Exception as exc:  # noqa: BLE001 — yfinance can raise opaque exceptions
            failed[ticker] = f"download error: {exc}"
            continue
        if data is None or data.empty:
            failed[ticker] = "no data returned"
            continue
        try:
            db.save_prices(ticker, data)
        except Exception as exc:  # noqa: BLE001
            failed[ticker] = f"save error: {exc}"
            continue
        collected.append(ticker)
    return CollectionResult(tickers_collected=collected, tickers_failed=failed)


__all__ = [
    "get_latest_prices",
    "get_price_history",
    "price_history_to_dataframe",
    "collect_prices",
]
