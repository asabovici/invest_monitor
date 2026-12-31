"""Fund holdings: which funds have holdings, refresh from SEC N-PORT, CSV upload, browse, delete.

The EDGAR client is built only when refreshing, so every other call works
without ``EDGAR_IDENTITY``.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import pandas as pd

from src.data.edgar import EdgarClient
from src.data.fund_holdings_refresh import ambiguous_identifiers, held_funds, refresh_fund_holdings
from src.data.ingestion import Ingester
from src.data.underlyings import (
    UnderlyingsBusy, coverage, priced_keys, set_manual_symbol, sync_underlyings, underlying_key, underlyings_lock,
)
from src.identifiers import clean_identifier
from src.services._db import _get_db
from src.services.schemas.fund_holdings import (
    AmbiguousIdentifier,
    FundHoldingsList,
    FundSnapshotInfo,
    FundStatus,
    HoldingRow,
    HoldingsPage,
    RefreshResult,
    UnderlyingCoverage,
    UnderlyingRow,
    UploadHoldingsRequest,
)
from src.services.tickers import stored_ticker

_FUND_TYPES = {"ETF", "Fund"}
_MAX_LIMIT = 500
logger = logging.getLogger(__name__)


def _text(value) -> str | None:
    return None if value is None or pd.isna(value) or value == "" else str(value)


def _number(value) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def _snapshot_infos(snaps: pd.DataFrame) -> list[FundSnapshotInfo]:
    """Newest first; CSV before EDGAR on the same date."""
    infos = [
        FundSnapshotInfo(as_of_date=str(r["as_of_date"]), source=r["source"],
                         filing_id=_text(r["filing_id"]), holdings=int(r["holdings"]))
        for _, r in snaps.iterrows()
    ]
    infos.sort(key=lambda i: i.source != "csv")
    infos.sort(key=lambda i: i.as_of_date, reverse=True)
    return infos


def _priced_share(df: pd.DataFrame, priced: set[str]) -> float | None:
    df = df[df["weight"] > 0]
    total = float(df["weight"].sum())
    if total <= 0:
        return 0.0
    keys = [underlying_key(r["isin"], r["cusip"], r["holding_ticker"]) for _, r in df.iterrows()]
    hit = sum(float(w) for k, w in zip(keys, df["weight"]) if k in priced)
    return hit / total


def _status(ticker: str, assets: pd.DataFrame, snaps: pd.DataFrame, refreshes: pd.DataFrame,
            db, priced: set[str]) -> FundStatus:
    asset = assets.loc[ticker] if ticker in assets.index else None
    infos = _snapshot_infos(snaps[snaps["fund_ticker"] == ticker])
    last = refreshes[refreshes["fund_ticker"] == ticker]
    return FundStatus(
        ticker=ticker,
        name=str(asset["name"]) if asset is not None else ticker,
        asset_type=str(asset["asset_type"]) if asset is not None else "",
        edgar_id=clean_identifier(asset["edgar_id"]) if asset is not None else None,
        snapshots=infos,
        in_use=infos[0] if infos else None,
        last_tried_at=_text(last.iloc[0]["last_tried_at"]) if not last.empty else None,
        last_status=_text(last.iloc[0]["status"]) if not last.empty else None,
        last_message=_text(last.iloc[0]["message"]) if not last.empty else None,
        priced_pct=None if not infos else _priced_share(
            db.get_fund_holdings(ticker, infos[0].as_of_date, sources=(infos[0].source,)), priced),
    )


def _assets(db) -> pd.DataFrame:
    df = db.get_all_assets()
    return df.drop_duplicates("ticker").set_index("ticker") if not df.empty else df.set_index("ticker")


def list_funds(data_dir: str) -> FundHoldingsList:
    """Held funds plus any other fund that has a snapshot, sorted by ticker."""
    db = _get_db(data_dir)
    assets, snaps, refreshes = _assets(db), db.list_fund_holdings_snapshots(), db.get_holdings_refresh()
    tickers = sorted(set(held_funds(db)) | set(snaps["fund_ticker"]))
    priced = priced_keys(db)
    cov = coverage(db, priced)
    tried = db.get_underlyings()["prices_tried_at"].dropna()
    return FundHoldingsList(
        funds=[_status(t, assets, snaps, refreshes, db, priced) for t in tickers],
        ambiguous=[AmbiguousIdentifier(ticker=t, isins=i) for t, i in sorted(ambiguous_identifiers(db).items())],
        identity_set=bool(os.environ.get("EDGAR_IDENTITY", "").strip()),
        underlyings=UnderlyingCoverage(**cov, last_priced_at=str(tried.max()) if len(tried) else None),
    )


def _fund_ticker(db, ticker: str, assets: pd.DataFrame | None = None) -> str:
    """The stored spelling of a fund ticker. Raises "not found" (unknown) or a 400 (not a fund)."""
    if assets is None:
        assets = _assets(db)
    stored = stored_ticker(set(assets.index), ticker)
    if stored not in assets.index:
        raise ValueError(f"Asset '{ticker}' not found.")
    if str(assets.loc[stored, "asset_type"]) not in _FUND_TYPES:
        raise ValueError(f"{stored} is not an ETF or Fund.")
    return stored


def _sync_quietly(db) -> None:
    """Add new holdings to ``underlyings``; skipped when a symbol/price update holds the lock."""
    try:
        with underlyings_lock(db):
            sync_underlyings(db)
    except UnderlyingsBusy:
        pass
    except Exception:  # the snapshot is already stored; the next job run resyncs
        logger.exception("Syncing underlyings after storing holdings failed")


def refresh(data_dir: str, tickers: list[str] | None = None, client: Any = None) -> RefreshResult:
    """Fetch the latest N-PORT snapshot for ``tickers`` (default: every held fund)."""
    db = _get_db(data_dir)
    if tickers is None:
        names = None
    else:
        assets = _assets(db)
        names = list(dict.fromkeys(_fund_ticker(db, t, assets) for t in tickers))
    result = refresh_fund_holdings(db, client or EdgarClient(), names)
    _sync_quietly(db)
    return RefreshResult(
        refreshed=result["refreshed"], unchanged=result["unchanged"], not_found=result["not_found"],
        failed=result["failed"], filled_identifiers=result["backfill"]["filled"],
    )


def _one_status(db, ticker: str) -> FundStatus:
    return _status(ticker, _assets(db), db.list_fund_holdings_snapshots(), db.get_holdings_refresh(),
                   db, priced_keys(db))


def upload_csv(data_dir: str, ticker: str, body: UploadHoldingsRequest) -> FundStatus:
    """Parse a vendor holdings CSV and store it as a ``csv`` snapshot. A bad file is a 400."""
    db = _get_db(data_dir)
    stored = _fund_ticker(db, ticker)
    holdings = Ingester(db).parse_fund_holdings_csv(body.csv_text.encode("utf-8"), stored)
    db.save_fund_holdings(stored, body.as_of_date.isoformat(), holdings, source="csv")
    _sync_quietly(db)
    return _one_status(db, stored)


def get_holdings_page(
    data_dir: str, ticker: str, as_of_date: str | None = None, source: str | None = None,
    q: str = "", offset: int = 0, limit: int = 100,
) -> HoldingsPage:
    """One page of a snapshot's rows by weight. Default snapshot is the one in use."""
    if offset < 0:
        raise ValueError("offset must not be negative")
    db = _get_db(data_dir)
    snaps = db.list_fund_holdings_snapshots()
    stored = stored_ticker(set(snaps["fund_ticker"]) | set(_assets(db).index), ticker)
    infos = [i for i in _snapshot_infos(snaps[snaps["fund_ticker"] == stored])
             if (source is None or i.source == source) and (as_of_date is None or i.as_of_date == as_of_date)]
    if not infos:
        raise ValueError(f"Holdings for {stored} do not exist.")
    snap = infos[0]
    df = db.get_fund_holdings(stored, snap.as_of_date, sources=(snap.source,))
    if q.strip():
        needle = q.strip().lower()
        hay = [df[c].fillna("").astype(str).str.lower().str.contains(needle, regex=False)
               for c in ("holding_ticker", "holding_name", "isin")]
        df = df[hay[0] | hay[1] | hay[2]]
    df = df.sort_values("weight", ascending=False, kind="stable")
    und = db.get_underlyings().set_index("key")
    priced = priced_keys(db)

    def _row(r) -> HoldingRow:
        key = underlying_key(r["isin"], r["cusip"], r["holding_ticker"])
        u = und.loc[key] if key in und.index else None
        return HoldingRow(
            holding_ticker=_text(r["holding_ticker"]), holding_name=_text(r["holding_name"]) or "",
            weight=float(r["weight"]), cusip=_text(r["cusip"]), isin=_text(r["isin"]),
            country=_text(r["country"]), asset_category=_text(r["asset_category"]),
            issuer_category=_text(r["issuer_category"]), value_usd=_number(r["value_usd"]),
            maturity_date=_text(r["maturity_date"]), coupon=_number(r["coupon"]),
            payoff=_text(r["payoff"]), sector=_text(r["sector"]),
            underlying_key=key if u is not None else None, symbol=_text(u["symbol"]) if u is not None else None,
            symbol_source=_text(u["symbol_source"]) if u is not None else None,
            priced=key in priced,
        )

    rows = [_row(r) for _, r in df.iloc[offset: offset + min(limit, _MAX_LIMIT)].iterrows()]
    return HoldingsPage(fund_ticker=stored, as_of_date=snap.as_of_date, source=snap.source,
                        total=len(df), offset=offset, rows=rows)


def delete_snapshot(data_dir: str, ticker: str, as_of_date: str, source: str) -> None:
    """Remove one snapshot. Raises "does not exist" if there is none."""
    db = _get_db(data_dir)
    snaps = db.list_fund_holdings_snapshots()
    stored = stored_ticker(set(snaps["fund_ticker"]), ticker)
    match = snaps[(snaps["fund_ticker"] == stored) & (snaps["as_of_date"] == as_of_date) & (snaps["source"] == source)]
    if match.empty:
        raise ValueError(f"Snapshot {stored} {as_of_date} ({source}) does not exist.")
    db.delete_fund_holdings(stored, as_of_date, source)


def set_symbol(data_dir: str, key: str, symbol: str | None) -> UnderlyingRow:
    """Set (or, when blank, clear) the manual symbol of an underlying. Unknown key: "not found"."""
    db = _get_db(data_dir)
    with underlyings_lock(db):
        row = set_manual_symbol(db, key, (symbol or "").strip() or None)
    return UnderlyingRow(key=row["key"], symbol=_text(row["symbol"]), symbol_source=_text(row["symbol_source"]),
                         currency=_text(row["currency"]), price_status=_text(row["price_status"]),
                         price_count=int(row["price_count"] or 0))
