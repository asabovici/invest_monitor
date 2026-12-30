"""Security master service: list, add and edit assets.

There is no delete: an asset in use would orphan the positions and trades that
name it, and Streamlit has none either. Editing writes the one asset's row
only; the constituents of a composite fund are not touched.
"""

from __future__ import annotations

import pandas as pd

from src.models import Asset, AssetType
from src.services._db import _get_db
from src.services.tickers import stored_ticker
from src.services.schemas.asset import (
    AssetList,
    AssetRow,
    CreateAssetRequest,
    UpdateAssetRequest,
)


def _id(value) -> str | None:
    return None if value is None or pd.isna(value) or value == "" else str(value)


def _check_identifiers(df: pd.DataFrame, ticker: str, isin: str | None, edgar_id: str | None,
                       asset_type: str) -> None:
    """Refuse an ISIN held by another ticker, and an EDGAR id on a non-fund."""
    if isin:
        taken = df[(df["isin"].fillna("").str.upper() == isin.upper()) & (df["ticker"] != ticker)]
        if not taken.empty:
            raise ValueError(f"ISIN {isin.upper()} already exists on {taken.iloc[0]['ticker']}.")
    if edgar_id and asset_type not in (AssetType.ETF.value, AssetType.FUND.value):
        raise ValueError("edgar_id is only for ETF and Fund assets.")


def _to_row(r) -> AssetRow:
    return AssetRow(
        ticker=str(r["ticker"]),
        name=str(r["name"]),
        asset_type=str(r["asset_type"]),
        currency=str(r["currency"]),
        sector=str(r["sector"]),
        income_rate=float(r["income_rate"]),
        payment_frequency=int(r["payment_frequency"]),
        cusip=_id(r["cusip"]),
        isin=_id(r["isin"]),
        edgar_id=_id(r["edgar_id"]),
    )


def list_assets(data_dir: str) -> AssetList:
    """Every asset, sorted by ticker."""
    df = _get_db(data_dir).get_all_assets()
    if df.empty:
        return AssetList(assets=[])
    return AssetList(assets=[_to_row(r) for _, r in df.sort_values("ticker").iterrows()])


def create_asset(data_dir: str, body: CreateAssetRequest) -> AssetRow:
    """Add an asset. Raises ``ValueError`` ("already exists") if the ticker is taken, in any case."""
    db = _get_db(data_dir)
    ticker = body.ticker.upper()
    existing = db.get_all_assets()
    if not existing.empty and ticker in {t.upper() for t in existing["ticker"]}:
        raise ValueError(f"Asset '{ticker}' already exists.")
    _check_identifiers(existing, ticker, body.isin, body.edgar_id, body.asset_type.value)
    db.add_asset(Asset(
        ticker=ticker,
        name=body.name,
        asset_type=body.asset_type,
        currency=body.currency,
        sector=body.sector,
        income_rate=body.income_rate,
        payment_frequency=body.payment_frequency,
        cusip=body.cusip or None,
        isin=body.isin or None,
        edgar_id=body.edgar_id or None,
    ))
    return _to_row(db.get_all_assets().set_index("ticker", drop=False).loc[ticker])


def update_asset(data_dir: str, ticker: str, body: UpdateAssetRequest) -> AssetRow:
    """Change the fields sent on one asset. Raises ``ValueError`` ("does not exist") if unknown."""
    db = _get_db(data_dir)
    df = db.get_all_assets()
    known = set() if df.empty else set(df["ticker"])
    stored = stored_ticker(known, ticker)
    if stored not in known:
        raise ValueError(f"Asset '{ticker.upper()}' does not exist.")

    changes = body.model_dump(exclude_unset=True)
    if "asset_type" in changes:
        changes["asset_type"] = changes["asset_type"].value
    at = df.index[df["ticker"] == stored]
    for column in ("cusip", "isin", "edgar_id"):
        if column in changes:
            changes[column] = changes[column] or None
    result = df.loc[at[0]]
    _check_identifiers(
        df, stored,
        changes["isin"] if "isin" in changes else _id(result["isin"]),
        changes["edgar_id"] if "edgar_id" in changes else _id(result["edgar_id"]),
        changes.get("asset_type", result["asset_type"]),
    )
    for column, value in changes.items():
        df.loc[at, column] = value
    db.update_assets_direct(df)
    return _to_row(db.get_all_assets().set_index("ticker", drop=False).loc[stored])


__all__ = ["list_assets", "create_asset", "update_asset"]
