"""Refresh fund holdings from SEC N-PORT and backfill security identifiers from them."""

from __future__ import annotations

import fcntl
import os
from contextlib import contextmanager
from typing import Any, Iterator

import pandas as pd

from src.database import Database
from src.identifiers import clean_identifier

_FUND_TYPES = {"ETF", "Fund"}
_ALL_SOURCES = ("csv", "edgar")
_EQUITY_CATEGORIES = {"EC", "EP"}
_INNER_MIN_WEIGHT = 0.01
_INNER_MAX_DEPTH = 2


def held_funds(db: Database) -> list[str]:
    """ETF and Fund tickers with a position in any portfolio, sorted."""
    held: set[str] = set()
    for name in db.list_portfolios():
        for pos in db.get_portfolio(name).positions:
            if pos.asset.asset_type.value in _FUND_TYPES:
                held.add(pos.asset.ticker)
    return sorted(held)


def _stored_filings(db: Database, fund: str) -> set[str]:
    snaps = db.list_fund_holdings_snapshots()
    snaps = snaps[(snaps["fund_ticker"] == fund) & (snaps["source"] == "edgar")]
    return {str(f) for f in snaps["filing_id"].dropna()}


def _inner_funds(holdings: pd.DataFrame) -> list[str]:
    if holdings.empty:
        return []
    mask = (
        (holdings["issuer_category"] == "RF")
        & (holdings["asset_category"] != "STIV")
        & (holdings["weight"] >= _INNER_MIN_WEIGHT)
        & holdings["holding_ticker"].notna()
    )
    return sorted(set(holdings.loc[mask, "holding_ticker"]))


def _fetch_and_store(db: Database, client: Any, ticker: str, edgar_id: str | None):
    """Returns (status, snapshot, message). Status: ok | unchanged | not_found | error."""
    try:
        snap = client.fetch_latest(ticker, edgar_id)
        if snap is None:
            return "not_found", None, ""
        if snap.filing_id in _stored_filings(db, ticker):
            return "unchanged", snap, ""
        db.save_fund_holdings(ticker, snap.as_of_date, snap.holdings, source="edgar", filing_id=snap.filing_id)
    except Exception as exc:  # fetch, parse and save errors are reported, not raised
        return "error", None, str(exc)
    return "ok", snap, ""


@contextmanager
def _refresh_lock(db: Database) -> Iterator[None]:
    """Exclusive, non-blocking, cross-process lock: one refresh per dataset at a time."""
    os.makedirs(db.data_dir, exist_ok=True)
    fd = os.open(os.path.join(db.data_dir, ".fund_holdings_refresh.lock"), os.O_CREAT | os.O_RDWR)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A fund holdings refresh is already running; try again when it finishes.") from None
        yield
    finally:
        os.close(fd)  # closing releases the flock


def refresh_fund_holdings(db: Database, client: Any, tickers: list[str] | None = None) -> dict:
    """Fetch and store the latest N-PORT snapshot for each fund, then backfill ISINs."""
    with _refresh_lock(db):
        return _refresh_fund_holdings(db, client, tickers)


def _refresh_fund_holdings(db: Database, client: Any, tickers: list[str] | None) -> dict:
    funds = held_funds(db) if tickers is None else list(tickers)
    assets = db.get_all_assets().drop_duplicates("ticker").set_index("ticker")

    def edgar_id_of(t: str) -> str | None:
        return clean_identifier(assets.loc[t, "edgar_id"]) if t in assets.index else None

    result: dict = {"refreshed": [], "unchanged": [], "not_found": [], "failed": []}
    inner: dict = {"refreshed": [], "unchanged": [], "not_found": [], "failed": []}
    visited = set(funds)
    buckets = {"ok": "refreshed", "unchanged": "unchanged", "not_found": "not_found"}

    def walk_inner(snap, depth: int) -> None:
        if depth > _INNER_MAX_DEPTH:
            return
        for t in _inner_funds(snap.holdings):
            if t in visited:
                continue
            visited.add(t)
            status, inner_snap, message = _fetch_and_store(db, client, t, edgar_id_of(t))
            if status == "error":
                inner["failed"].append(f"{t}: {message}")
                continue
            inner[buckets[status]].append(t)
            if inner_snap is not None:
                walk_inner(inner_snap, depth + 1)

    for t in funds:
        status, snap, message = _fetch_and_store(db, client, t, edgar_id_of(t))
        if status == "error":
            db.record_holdings_refresh(t, "error", message)
            result["failed"].append(f"{t}: {message}")
            continue
        db.record_holdings_refresh(t, status, filing_id=snap.filing_id if snap else None)
        result[buckets[status]].append(t)
        if snap is not None:
            walk_inner(snap, 1)

    result["inner"] = inner
    result["backfill"] = backfill_identifiers(db)
    return result


def _isin_candidates(db: Database) -> dict[str, dict[str, set[str]]]:
    """Per equity ticker: ISIN -> CUSIPs seen on that ISIN, from every fund's newest snapshot."""
    seen: dict[str, dict[str, set[str]]] = {}
    for fund in db.list_funds_with_holdings(sources=_ALL_SOURCES):
        rows = db.get_fund_holdings(fund, sources=_ALL_SOURCES)
        rows = rows[rows["asset_category"].isin(_EQUITY_CATEGORIES) & rows["holding_ticker"].notna()]
        for _, r in rows.iterrows():
            isin = clean_identifier(r["isin"])
            if isin is None:
                continue
            cusips = seen.setdefault(str(r["holding_ticker"]).upper(), {}).setdefault(isin, set())
            cusip = clean_identifier(r["cusip"])
            if cusip:
                cusips.add(cusip)
    return seen


def _plan_backfill(db: Database) -> tuple[pd.DataFrame, dict[str, tuple[str, str | None]], dict[str, list[str]]]:
    assets = db.get_all_assets()
    candidates = _isin_candidates(db)
    taken = {i for i in assets["isin"].dropna() if i}
    fills: dict[str, tuple[str, str | None]] = {}
    ambiguous: dict[str, list[str]] = {}
    for _, a in assets.iterrows():
        if a["asset_type"] != "Stock" or clean_identifier(a["isin"]) is not None:
            continue
        found = candidates.get(a["ticker"].upper())
        if not found:
            continue
        isins = sorted(found)
        if len(isins) == 1 and isins[0] not in taken:
            cusips = found[isins[0]]
            fills[a["ticker"]] = (isins[0], next(iter(cusips)) if len(cusips) == 1 else None)
            taken.add(isins[0])
        else:
            ambiguous[a["ticker"]] = isins
    return assets, fills, ambiguous


def ambiguous_identifiers(db: Database) -> dict[str, list[str]]:
    """Stock tickers whose ISIN can't be settled from fund holdings (read-only)."""
    return _plan_backfill(db)[2]


def backfill_identifiers(db: Database) -> dict:
    """Fill a Stock's missing ISIN (and CUSIP) when fund holdings agree on exactly one."""
    assets, fills, ambiguous = _plan_backfill(db)
    if fills:
        assets = assets.copy()
        for ticker, (isin, cusip) in fills.items():
            idx = assets.index[assets["ticker"] == ticker]
            assets.loc[idx, "isin"] = isin
            if cusip and all(clean_identifier(v) is None for v in assets.loc[idx, "cusip"]):
                assets.loc[idx, "cusip"] = cusip
        db.update_assets_direct(assets)
    return {"filled": sorted(fills), "ambiguous": ambiguous}
