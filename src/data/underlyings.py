"""Underlyings table: every equity held inside a fund, with its exchange symbol and price status.

``sync_underlyings`` needs no network; it builds the table from stored holdings snapshots.
"""

from __future__ import annotations

import fcntl
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from src.data.openfigi import RateLimited
from src.data.symbols import choose_listing, currency_of, us_symbol, yf_symbol
from src.database.database import Database

MIN_PRICES = 30
LOCK_MESSAGE = "Underlying symbols or prices are already being updated; try again when that finishes."

_EQUITY_CATEGORIES = {"EC", "EP"}
_IDENTITY = ("isin", "cusip", "ticker", "name", "country", "holding_currency")
_SYMBOL_RE = re.compile(r"^[A-Z0-9.\-=^]{1,24}$")


class UnderlyingsBusy(ValueError):
    """Another symbol/price update holds the lock."""


def _clean(v):
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def underlying_key(isin, cusip, ticker) -> str | None:
    isin, cusip, ticker = _clean(isin), _clean(cusip), _clean(ticker)
    if isin:
        return str(isin)
    if cusip:
        return str(cusip)
    if ticker:
        return "TICKER:" + str(ticker).upper()
    return None


def _qualifies(r) -> bool:
    cat = _clean(r.get("asset_category"))
    if cat is not None:
        if cat not in _EQUITY_CATEGORIES:
            return False
    elif str(_clean(r.get("asset_type")) or "").lower() not in ("stock", "etf", "equity"):
        return False
    if _clean(r.get("is_derivative")) in (True, "True", "true", 1):
        return False
    if _clean(r.get("payoff")) == "Short":
        return False
    w = _clean(r.get("weight"))
    return w is not None and float(w) > 0


def _candidate_rows(db: Database) -> dict[str, dict]:
    snaps = db.list_fund_holdings_snapshots()
    found: dict[str, dict] = {}
    if snaps.empty:
        return found
    newest = snaps.groupby(["fund_ticker", "source"])["as_of_date"].max().reset_index()
    for _, s in newest.iterrows():
        df = db.get_fund_holdings(s["fund_ticker"], s["as_of_date"], sources=(s["source"],))
        for r in df.to_dict("records"):
            if not _qualifies(r):
                continue
            ident = {
                "isin": _clean(r.get("isin")), "cusip": _clean(r.get("cusip")),
                "ticker": _clean(r.get("holding_ticker")), "name": _clean(r.get("holding_name")),
                "country": _clean(r.get("country")), "holding_currency": _clean(r.get("currency")),
            }
            key = underlying_key(ident["isin"], ident["cusip"], ident["ticker"])
            if key is None:
                continue
            cur = found.setdefault(key, {c: None for c in _IDENTITY})
            for c in _IDENTITY:
                if cur[c] is None and ident[c] is not None:
                    cur[c] = ident[c]
    return found


def _blank_prices(status: str) -> dict:
    return {"price_status": status, "first_price_date": None, "last_price_date": None,
            "price_count": 0, "prices_tried_at": None}


def _initial(row: dict) -> dict:
    """Symbol fields for a row under the new-key rule."""
    isin, cusip = row.get("isin"), row.get("cusip")
    us = (isin and str(isin).upper().startswith("US")) or (not isin and row.get("country") in (None, "US"))
    sym = us_symbol(row.get("ticker")) if us else None
    if sym:
        return {"symbol": sym, "currency": currency_of(sym), "exch_code": None,
                "symbol_source": "holding", "mapped_at": None, **_blank_prices("pending")}
    src = "pending" if (isin or cusip) else "none"
    return {"symbol": None, "currency": None, "exch_code": None, "symbol_source": src,
            "mapped_at": None, **_blank_prices("none")}


def _direct_assets(db: Database) -> tuple[dict, set]:
    a = db.get_all_assets()
    a = a[~a["asset_type"].isin(["Cash", "CD"])]
    by_isin = {str(i).upper(): t for t, i in zip(a["ticker"], a["isin"]) if _clean(i)}
    return by_isin, set(a["ticker"])


def _file_stats(db: Database, ticker: str) -> dict:
    wide = db.get_underlying_prices([ticker])
    if wide.empty or ticker not in wide.columns:
        return {"first_price_date": None, "last_price_date": None, "price_count": 0}
    s = wide[ticker].dropna()
    if s.empty:
        return {"first_price_date": None, "last_price_date": None, "price_count": 0}
    return {"first_price_date": s.index.min().date().isoformat(),
            "last_price_date": s.index.max().date().isoformat(), "price_count": int(len(s))}


def sync_underlyings(db: Database) -> dict:
    candidates = _candidate_rows(db)
    existing = {r["key"]: {k: _clean(v) for k, v in r.items()} for r in db.get_underlyings().to_dict("records")}
    by_isin, tickers = _direct_assets(db)
    added = 0

    for key, ident in candidates.items():
        if key in existing:
            row = existing[key]
            row.update(ident)
            if row["symbol_source"] in ("none", "pending"):
                fresh = _initial(row)
                if fresh["symbol_source"] == "holding":
                    row.update(fresh)
        else:
            row = {"key": key, **ident, **_initial(ident)}
            existing[key] = row
            added += 1

    def match(row) -> str | None:
        isin = row.get("isin")
        tk = by_isin.get(str(isin).upper()) if isin else None
        if tk is None and row.get("symbol") in tickers:
            tk = row["symbol"]
        return tk

    direct = 0
    for row in existing.values():
        if row["symbol_source"] == "manual":
            continue
        tk = match(row)  # a direct row keeps its symbol while its ISIN or current symbol still matches (R2)
        if tk is None and row["symbol_source"] == "direct":
            row.update(_initial(row))  # no longer held: back to the new-key rule, then re-matched
            tk = match(row)
        if tk is not None:
            row.update({"symbol": tk, "currency": currency_of(tk), "exch_code": None,
                        "symbol_source": "direct", "mapped_at": None,
                        "price_status": "direct", "prices_tried_at": None, **_file_stats(db, tk)})
            direct += 1

    out = pd.DataFrame(list(existing.values()))
    db.save_underlyings(out)
    return {"added": added, "total": len(existing), "direct": direct}


def set_manual_symbol(db: Database, key: str, symbol: str | None) -> dict:
    df = db.get_underlyings()
    idx = df.index[df["key"] == key]
    if len(idx) == 0:
        raise ValueError(f"Underlying '{key}' not found.")
    sym = None
    if symbol is not None:
        sym = symbol.strip().upper()
        if not _SYMBOL_RE.match(sym):
            raise ValueError("Symbol must be 1–24 characters: letters, digits, . - = ^")
    i = idx[0]
    row = {k: _clean(v) for k, v in df.loc[i].to_dict().items()}
    if sym is not None:
        row.update({"symbol": sym, "currency": currency_of(sym), "exch_code": None,
                    "symbol_source": "manual",
                    "mapped_at": pd.Timestamp.now(tz="UTC").isoformat(), **_blank_prices("pending")})
    else:
        row.update(_initial(row))
    df = df.astype(object)
    for c, v in row.items():
        df.at[i, c] = v
    db.save_underlyings(df)
    return {k: _clean(v) for k, v in db.get_underlyings().loc[i].to_dict().items()}


def priced_keys(db: Database) -> set[str]:
    """Keys with a symbol and at least MIN_PRICES closes.

    A symbol that is a held, non-cash ticker (direct rows, and manual rows set to one) is priced from
    its live prices/<T>.parquet file: those files grow daily and the price run never downloads them.
    """
    df = db.get_underlyings()
    mapped = df["symbol"].notna() & (df["symbol"] != "")
    counts = df["price_count"].copy()
    _, tickers = _direct_assets(db)
    for i in df.index[mapped & df["symbol"].isin(tickers)]:
        counts[i] = _file_stats(db, df.at[i, "symbol"])["price_count"]
    return set(df.loc[mapped & (counts >= MIN_PRICES), "key"])


def _in_use_snapshots(db: Database) -> dict[str, tuple[str, str]]:
    """fund -> (as_of_date, source) of the snapshot in use: newest date, CSV before EDGAR on the same date."""
    snaps = db.list_fund_holdings_snapshots()
    out: dict[str, tuple[str, str]] = {}
    for fund, g in snaps.groupby("fund_ticker"):
        rows = sorted(zip(g["as_of_date"].astype(str), g["source"]), key=lambda t: t[1] != "csv")
        out[str(fund)] = max(rows, key=lambda t: t[0])  # max keeps the first (CSV) of equal dates
    return out


def _fund_values(db: Database) -> dict[str, float]:
    """Held fund -> Σ quantity × last close (prices/<fund>.parquet), falling back to quantity × cost basis."""
    qty: dict[str, float] = {}
    cost: dict[str, float] = {}
    for name in db.list_portfolios():
        for pos in db.get_portfolio(name).positions:
            if pos.asset.asset_type.value in ("ETF", "Fund"):
                t = pos.asset.ticker
                qty[t] = qty.get(t, 0.0) + float(pos.quantity)
                cost[t] = cost.get(t, 0.0) + float(pos.quantity) * float(pos.cost_basis)
    values = {}
    for t, q in qty.items():
        path = db._prices_path(t)
        last = None
        if os.path.exists(path):
            s = pd.read_parquet(path)["price"].dropna()
            last = float(s.iloc[-1]) if not s.empty else None
        values[t] = q * last if last is not None else cost[t]
    return values


def key_exposure(db: Database) -> dict[str, float]:
    """Each underlying key's share of held fund value, from every held fund's in-use snapshot.

    exposure(key) = Σ_f value_f × w(key, f) / Σ positive w_f. When no held fund has a known value,
    every fund with a snapshot counts 1.0, so the result is the summed normalised weights.
    """
    in_use = _in_use_snapshots(db)
    values = {f: v for f, v in _fund_values(db).items() if f in in_use and v > 0}
    if not values:
        values = {f: 1.0 for f in in_use}
    out: dict[str, float] = {}
    for fund, value in values.items():
        as_of, source = in_use[fund]
        df = db.get_fund_holdings(fund, as_of, sources=(source,))
        if df.empty:
            continue
        df = df[pd.to_numeric(df["weight"], errors="coerce") > 0]
        total = float(df["weight"].astype(float).sum())
        if total <= 0:
            continue
        for r in df.to_dict("records"):
            key = underlying_key(r.get("isin"), r.get("cusip"), r.get("holding_ticker"))
            if key is not None:
                out[key] = out.get(key, 0.0) + value * float(r["weight"]) / total
    return out


def coverage(db: Database, priced: set[str] | None = None) -> dict:
    df = db.get_underlyings()
    mapped = df["symbol"].notna() & (df["symbol"] != "")
    if priced is None:
        priced = priced_keys(db)
    return {"total": int(len(df)), "mapped": int(mapped.sum()), "priced": len(priced)}


@contextmanager
def underlyings_lock(db: Database) -> Iterator[None]:
    """Exclusive, non-blocking, cross-process lock: one symbol/price update per dataset at a time."""
    os.makedirs(db.data_dir, exist_ok=True)
    fd = os.open(os.path.join(db.data_dir, ".underlyings.lock"), os.O_CREAT | os.O_RDWR)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UnderlyingsBusy(LOCK_MESSAGE) from None
        yield
    finally:
        os.close(fd)  # closing releases the flock


def _parse(ts: str) -> datetime:
    d = datetime.fromisoformat(ts)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _stale(mapped_at, now: str, retry_days: int) -> bool:
    if mapped_at is None:
        return True
    try:
        return _parse(mapped_at) < _parse(now) - timedelta(days=retry_days)
    except (TypeError, ValueError):
        return True


def _apply_result(df: pd.DataFrame, i, res: dict, now: str) -> bool:
    """Write one OpenFIGI result onto row ``i``; True if it produced a symbol."""
    best = None
    data = res.get("data") if isinstance(res, dict) else None
    if data:
        best = choose_listing(data, _clean(df.at[i, "isin"]), _clean(df.at[i, "holding_currency"]))
    sym = yf_symbol(best["exchCode"], best["ticker"]) if best else None
    if sym:
        vals = {"symbol": sym, "currency": currency_of(sym), "exch_code": best["exchCode"],
                "symbol_source": "openfigi", "price_status": "pending"}
    else:
        vals = {"symbol": None, "currency": None, "exch_code": None,
                "symbol_source": "none", "price_status": "none"}
    for c, v in {**vals, "mapped_at": now}.items():
        df.at[i, c] = v
    return bool(sym)


def map_symbols(db: Database, client, now: str, deadline: float | None = None, retry_days: int = 7) -> dict:
    """Map pending (and stale unmapped) underlyings through OpenFIGI. The caller holds the lock."""
    df = db.get_underlyings().astype(object)
    todo = []
    for i in df.index:
        src = df.at[i, "symbol_source"]
        has_id = _clean(df.at[i, "isin"]) or _clean(df.at[i, "cusip"])
        if src == "pending" or (src == "none" and has_id and _stale(_clean(df.at[i, "mapped_at"]), now, retry_days)):
            todo.append(i)
    exposure = key_exposure(db)
    todo.sort(key=lambda i: (-exposure.get(df.at[i, "key"], 0.0), df.at[i, "key"]))  # biggest exposure first
    mapped = unmapped = 0
    done = 0
    rate_limited = False
    error = None
    size = client.batch_size
    for start in range(0, len(todo), size):
        if deadline is not None and time.monotonic() > deadline:
            break
        chunk = todo[start:start + size]
        jobs = []
        for i in chunk:
            isin = _clean(df.at[i, "isin"])
            jobs.append({"idType": "ID_ISIN", "idValue": isin} if isin
                        else {"idType": "ID_CUSIP", "idValue": _clean(df.at[i, "cusip"])})
        try:
            results = client.map(jobs)
        except RateLimited:
            rate_limited = True
            break
        except (RuntimeError, requests.RequestException, ValueError) as exc:
            error = str(exc)
            break
        for i, res in zip(chunk, results):
            if _apply_result(df, i, res, now):
                mapped += 1
            else:
                unmapped += 1
        done += len(chunk)
        db.save_underlyings(df)
    return {"mapped": mapped, "unmapped": unmapped, "remaining": len(todo) - done,
            "rate_limited": rate_limited, "error": error}


def update_underlyings(db: Database, figi_client, price_source, minutes: float | None, sleep=time.sleep) -> dict:
    """Sync, map and price every fund underlying under one lock and one shared time budget.

    With a budget and prices waiting, mapping gets at most half of it so prices always get a turn.
    Prices still run after mapping stops on its deadline or a rate limit, for the symbols already known.
    """
    from src.data.underlying_prices import collect_underlying_prices, has_price_work  # lazy: circular import

    started = time.monotonic()
    deadline = None if minutes is None else started + minutes * 60
    with underlyings_lock(db):
        now = datetime.now(timezone.utc).isoformat()
        today = datetime.now().date().isoformat()
        sync = sync_underlyings(db)
        map_deadline = deadline
        if deadline is not None and has_price_work(db, today):
            map_deadline = started + minutes * 30
        mapped = map_symbols(db, figi_client, now, deadline=map_deadline)
        prices = collect_underlying_prices(db, price_source, today, deadline=deadline, sleep=sleep)
    return {"sync": sync, "map": mapped, "prices": prices, "coverage": coverage(db)}
