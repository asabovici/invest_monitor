"""Price collection for fund underlyings and FX rates, in resumable batches.

The caller holds ``underlyings_lock``; nothing here takes it.
"""

from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta

import pandas as pd

from src.data.openfigi import RateLimited
from src.data.symbols import fx_symbol
from src.database.database import Database

_NO_DATA_RETRY_DAYS = 7
_OVERLAP_DAYS = 7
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
            data = yf.download(symbols, start=start, auto_adjust=True, progress=False, threads=True)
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


def collect_underlying_prices(
    db: Database, source, today: str, batch_size: int = 200, deadline: float | None = None,
    pause: float = 1.0, sleep=time.sleep,
) -> dict:
    today_d = date.fromisoformat(today)
    default_start = history_start(db, today_d)
    direct = _direct_tickers(db)
    df = db.get_underlyings().astype(object)
    stats = db.underlying_price_stats()
    last = dict(zip(stats["symbol"], stats["last"]))

    targets = [i for i in df.index if _is_target(df.loc[i], today_d, direct)]
    groups: dict[str, list] = {}
    for i in targets:
        groups.setdefault(_start_for(last, df.at[i, "symbol"], default_start), []).append(i)

    batches = []
    for start in sorted(groups):
        idxs = sorted(groups[start], key=lambda i: df.at[i, "symbol"])
        for k in range(0, len(idxs), batch_size):
            batches.append((start, idxs[k:k + batch_size]))

    downloaded = no_data = done = 0
    rate_limited = False
    error = None
    stopped = False
    for start, chunk in batches:
        if deadline is not None and time.monotonic() > deadline:
            stopped = True
            break
        symbols = [df.at[i, "symbol"] for i in chunk]
        try:
            frame, errors = source.download(symbols, start)
        except RateLimited:
            rate_limited = stopped = True
            break
        except Exception as exc:  # noqa: BLE001 - any source failure stops the run with progress saved
            error = str(exc) or type(exc).__name__
            stopped = True
            break
        long = _long(frame, symbols)
        if not long.empty:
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
            has_store = sym in st.index
            if sym in got or has_store:  # stored history is never downgraded
                df.at[i, "price_status"] = "ok"
                downloaded += 1
            else:
                df.at[i, "price_status"] = "no_data"
                no_data += 1
            df.at[i, "prices_tried_at"] = today
        db.save_underlyings(df)
        done += len(chunk)
        sleep(pause)

    fx: list[str] = []
    if not stopped:
        if deadline is not None and time.monotonic() > deadline:
            stopped = True
        else:
            fx, rate_limited, error = _collect_fx(
                db, source, df, default_start, rate_limited, error, refresh=done > 0, deadline=deadline)

    return {"downloaded": downloaded, "no_data": no_data, "fx": fx,
            "remaining": len(targets) - done, "rate_limited": rate_limited, "error": error}


def _collect_fx(db, source, df, default_start, rate_limited, error, refresh, deadline=None):
    ok = df[df["price_status"] == "ok"]
    currencies = sorted({c for c in (_clean(v) for v in ok["currency"]) if c and c != "USD"})
    syms = {c: fx_symbol(c) for c in currencies}
    if not syms:
        return [], rate_limited, error
    stats = db.underlying_price_stats(list(syms.values()))
    last = dict(zip(stats["symbol"], stats["last"]))
    by_start: dict[str, list[str]] = {}
    for c, s in syms.items():
        if not refresh and s in last:  # nothing new this run: only fetch rates never stored
            continue
        by_start.setdefault(_start_for(last, s, default_start), []).append(s)
    for start in sorted(by_start):
        if deadline is not None and time.monotonic() > deadline:
            break
        group = by_start[start]
        try:
            frame, _ = source.download(group, start)
        except RateLimited:
            return _fx_with_data(db, syms), True, error
        except Exception as exc:  # noqa: BLE001
            return _fx_with_data(db, syms), rate_limited, str(exc) or type(exc).__name__
        long = _long(frame, group)
        if not long.empty:
            db.upsert_underlying_prices(long)
    return _fx_with_data(db, syms), rate_limited, error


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
