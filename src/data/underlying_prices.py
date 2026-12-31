"""Price collection for fund underlyings and FX rates, in resumable batches.

The caller holds ``underlyings_lock``; nothing here takes it.
"""

from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from src.data.openfigi import RateLimited
from src.data.symbols import fx_symbol
from src.data.underlyings import key_exposure
from src.database.database import Database

_NO_DATA_RETRY_DAYS = 7
_OVERLAP_DAYS = 7
_MAX_STALE_DAYS = 30
_SPLICE_TOLERANCE = 0.001  # a refresh off the stored closes by more than 0.1% means Yahoo re-adjusted history
_RATE_MARKERS = ("Rate limit", "Too Many Requests")
_MISSING_MARKERS = ("possibly delisted", "no data found", "no timezone found", "yfpricesmissingerror",
                    "yftzmissingerror", "no price data")


class YFinancePriceSource:
    """yfinance behind a small interface so tests can pass a fake."""

    def download(self, symbols: list[str], start: str) -> tuple[pd.DataFrame, dict[str, str]]:
        import yfinance as yf
        from yfinance import shared
        from yfinance.exceptions import YFRateLimitError

        for s in symbols:
            shared._ERRORS.pop(s, None)
        try:
            data = yf.download(symbols, start=start, auto_adjust=True, progress=False, threads=4)
        except YFRateLimitError as exc:
            raise RateLimited(str(exc)) from exc
        errors = {s: str(shared._ERRORS[s]) for s in symbols if s in shared._ERRORS}
        if any(m in msg for msg in errors.values() for m in _RATE_MARKERS):
            raise RateLimited("yfinance rate limit")
        if len(errors) == len(symbols) and not any(
            m in msg.lower() for msg in errors.values() for m in _MISSING_MARKERS
        ):
            # yfinance swallows network failures per ticker; every symbol failing without a
            # missing-data message means the download itself failed, not that the symbols have no data.
            raise RuntimeError(f"yfinance download failed: {next(iter(errors.values()))}")
        if data is None or data.empty:
            return pd.DataFrame(columns=symbols), errors
        close = data["Close"]
        if isinstance(close, pd.Series):
            close = close.to_frame(symbols[0])
        return close, errors


def _clean(v):
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, str):
        return v.strip() or None
    return v


def _direct_tickers(db: Database) -> set[str]:
    a = db.get_all_assets()
    return set(a.loc[~a["asset_type"].isin(["Cash", "CD"]), "ticker"])


def history_start(db: Database, today: date | None = None) -> str:
    """Earliest first date over directly held, non-cash price files; today - 5 years if none."""
    a = db.get_all_assets()
    firsts = []
    for t in a.loc[~a["asset_type"].isin(["Cash", "CD"]), "ticker"]:
        path = db._prices_path(t)
        if not os.path.exists(path):
            continue
        idx = pd.read_parquet(path).index
        if len(idx):
            firsts.append(pd.Timestamp(idx.min()).date())
    if firsts:
        return min(firsts).isoformat()
    return ((today or date.today()) - timedelta(days=5 * 365)).isoformat()


def _day(ts) -> date | None:
    ts = _clean(ts)
    if ts is None:
        return None
    try:
        return datetime.fromisoformat(str(ts)).date()
    except ValueError:
        return None


def _is_target(row, today: date, direct: set[str]) -> bool:
    sym = _clean(row["symbol"])
    if not sym or sym in direct:
        return False
    if row["symbol_source"] == "direct" or row["price_status"] == "direct":
        return False
    tried = _day(row["prices_tried_at"])
    if tried is None:  # never tried, or unparseable: stale
        return True
    if tried >= today:
        return False
    if row["price_status"] == "no_data":
        return (today - tried).days >= _NO_DATA_RETRY_DAYS
    return True


def _start_for(stats_last: dict, sym: str, default: str) -> str:
    last = stats_last.get(sym)
    if last is None:
        return default
    return (pd.Timestamp(last) - timedelta(days=_OVERLAP_DAYS)).date().isoformat()


def _long(frame: pd.DataFrame, symbols: list[str]) -> pd.DataFrame:
    cols = [s for s in symbols if s in frame.columns]
    if not cols:
        return pd.DataFrame(columns=["symbol", "date", "close"])
    wide = frame[cols].copy()
    wide.index = pd.to_datetime(wide.index)
    if wide.index.tz is not None:
        wide.index = wide.index.tz_localize(None)
    wide.index.name = "date"
    long = wide.reset_index().melt(id_vars="date", var_name="symbol", value_name="close").dropna(subset=["close"])
    return long[["symbol", "date", "close"]]


def _splice(db: Database, long: pd.DataFrame, stored: pd.DataFrame) -> None:
    """Rescale stored closes before the fetched range when the overlap shows a new adjustment.

    Adjusted closes are rescaled by Yahoo after every split or dividend; a refresh that only covers
    recent dates would otherwise leave older closes on the old scale, a permanent step in the series.
    """
    for sym, g in long.groupby("symbol"):
        if stored.empty or sym not in stored.columns:
            continue
        old = stored[sym].dropna()
        new = g.set_index("date")["close"].astype(float)
        common = old.index.intersection(new.index)
        common = common[(old[common] != 0).to_numpy()]
        if not len(common):
            continue
        ratio = float((new[common] / old[common]).median())
        if np.isfinite(ratio) and ratio > 0 and abs(ratio - 1) > _SPLICE_TOLERANCE:
            db.rescale_underlying_prices(sym, new.index.min(), ratio)


def _missing_data(msg: str | None) -> bool:
    return msg is None or any(m in str(msg).lower() for m in _MISSING_MARKERS)


def _targets(df: pd.DataFrame, today: date, direct: set[str]) -> list:
    return [i for i in df.index if _is_target(df.loc[i], today, direct)]


def has_price_work(db: Database, today: str) -> bool:
    """True when some mapped underlying is due for a price download."""
    df = db.get_underlyings()
    return bool(_targets(df, date.fromisoformat(today), _direct_tickers(db)))


def _priority(df: pd.DataFrame, i, today: date, exposure: dict[str, float]) -> float:
    """Exposure × staleness: days since the last stored close, capped at 30 (30 when none is stored)."""
    last = _day(df.at[i, "last_price_date"])
    stale = _MAX_STALE_DAYS if last is None else min(max((today - last).days, 0), _MAX_STALE_DAYS)
    return exposure.get(df.at[i, "key"], 0.0) * stale


def collect_underlying_prices(
    db: Database, source, today: str, batch_size: int = 50, deadline: float | None = None,
    pause: float = 45.0, sleep=time.sleep,
) -> dict:
    """FX rates first, then symbols in priority order (exposure × staleness), ``pause`` seconds between batches.

    batch_size=50 and pause=45 s are an unverified guess at Yahoo's limiter (see src/data/CLAUDE.md).
    """
    today_d = date.fromisoformat(today)
    default_start = history_start(db, today_d)
    direct = _direct_tickers(db)
    df = db.get_underlyings().astype(object)
    stats = db.underlying_price_stats()
    last = dict(zip(stats["symbol"], stats["last"]))

    targets = _targets(df, today_d, direct)
    exposure = key_exposure(db) if targets else {}
    targets.sort(key=lambda i: (-_priority(df, i, today_d, exposure), df.at[i, "key"]))
    batches = [targets[k:k + batch_size] for k in range(0, len(targets), batch_size)]

    fx, rate_limited, error, stopped = _collect_fx(db, source, df, default_start, bool(targets), deadline)

    downloaded = no_data = done = retry = 0
    for n, chunk in enumerate(batches):
        if stopped:
            break
        if n:
            sleep(pause)
        if deadline is not None and time.monotonic() > deadline:
            break
        symbols = list(dict.fromkeys(df.at[i, "symbol"] for i in chunk))
        start = min(_start_for(last, s, default_start) for s in symbols)
        try:
            frame, errors = source.download(symbols, start)
        except RateLimited:
            rate_limited = True
            break
        except Exception as exc:  # noqa: BLE001 - any source failure stops the run with progress saved
            error = str(exc) or type(exc).__name__
            break
        long = _long(frame, symbols)
        if not long.empty:
            _splice(db, long, db.get_underlying_prices(symbols))
            db.upsert_underlying_prices(long)
        st = db.underlying_price_stats(symbols).set_index("symbol")
        got = set(long["symbol"])
        for i in chunk:
            sym = df.at[i, "symbol"]
            if sym in st.index:
                s = st.loc[sym]
                df.at[i, "first_price_date"] = pd.Timestamp(s["first"]).date().isoformat()
                df.at[i, "last_price_date"] = pd.Timestamp(s["last"]).date().isoformat()
                df.at[i, "price_count"] = int(s["count"])
            if sym in got or sym in st.index:  # stored history is never downgraded
                df.at[i, "price_status"] = "ok"
                downloaded += 1
            elif _missing_data(errors.get(sym)):
                df.at[i, "price_status"] = "no_data"
                no_data += 1
            else:  # a per-symbol failure that is not "no data": stays pending, tried again next run
                retry += 1
                continue
            df.at[i, "prices_tried_at"] = today
        db.save_underlyings(df)
        done += len(chunk)

    return {"downloaded": downloaded, "no_data": no_data, "fx": fx,
            "remaining": len(targets) - done + retry, "rate_limited": rate_limited, "error": error}


def _collect_fx(db, source, df, default_start, refresh, deadline=None):
    """FX for the currency of every row with a symbol. Returns (currencies with data, rate_limited, error, stopped).

    Without symbol work this run (``refresh`` false) only rates never stored are fetched.
    """
    mapped = df[df["symbol"].map(_clean).notna()]
    currencies = sorted({c for c in (_clean(v) for v in mapped["currency"]) if c and c != "USD"})
    syms = {c: fx_symbol(c) for c in currencies}
    if not syms:
        return [], False, None, False
    stats = db.underlying_price_stats(list(syms.values()))
    last = dict(zip(stats["symbol"], stats["last"]))
    by_start: dict[str, list[str]] = {}
    for c, s in syms.items():
        if not refresh and s in last:
            continue
        by_start.setdefault(_start_for(last, s, default_start), []).append(s)
    for start in sorted(by_start):
        if deadline is not None and time.monotonic() > deadline:
            return _fx_with_data(db, syms), False, None, True
        group = by_start[start]
        try:
            frame, _ = source.download(group, start)
        except RateLimited:
            return _fx_with_data(db, syms), True, None, True
        except Exception as exc:  # noqa: BLE001
            return _fx_with_data(db, syms), False, str(exc) or type(exc).__name__, True
        long = _long(frame, group)
        if not long.empty:
            db.upsert_underlying_prices(long)
    return _fx_with_data(db, syms), False, None, False


def _fx_with_data(db, syms: dict[str, str]) -> list[str]:
    have = set(db.underlying_price_stats(list(syms.values()))["symbol"])
    return [c for c, s in syms.items() if s in have]


def get_fx_rates(db: Database, currencies: list[str], start: str | None = None) -> pd.DataFrame:
    """Wide USD-per-unit rates, one column per currency code; USD is 1.0 when asked."""
    codes = list(dict.fromkeys(currencies))
    sym = {c: fx_symbol(c) for c in codes if c != "USD"}
    wide = db.get_underlying_prices(list(sym.values()), start=start) if sym else pd.DataFrame()
    out = pd.DataFrame(index=wide.index if not wide.empty else pd.DatetimeIndex([], name="date"))
    for c in codes:
        if c == "USD":
            out[c] = 1.0
        elif sym[c] in wide.columns:
            out[c] = wide[sym[c]]
    return out
