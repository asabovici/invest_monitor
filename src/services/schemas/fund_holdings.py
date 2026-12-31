"""Pydantic schemas for fund holdings (``/fund-holdings``)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from src.services.tickers import Ticker

HoldingsSource = Literal["csv", "edgar"]


class FundSnapshotInfo(BaseModel):
    as_of_date: str
    source: HoldingsSource
    filing_id: str | None = None
    holdings: int


class FundStatus(BaseModel):
    ticker: str
    name: str
    asset_type: str
    edgar_id: str | None = None
    snapshots: list[FundSnapshotInfo]  # newest first
    in_use: FundSnapshotInfo | None = None
    last_tried_at: str | None = None
    last_status: str | None = None
    last_message: str | None = None


class AmbiguousIdentifier(BaseModel):
    ticker: str
    isins: list[str]


class FundHoldingsList(BaseModel):
    funds: list[FundStatus]
    ambiguous: list[AmbiguousIdentifier]
    identity_set: bool


class RefreshRequest(BaseModel):
    tickers: list[Ticker] | None = Field(None, max_length=100)


class RefreshResult(BaseModel):
    refreshed: list[str]
    unchanged: list[str]
    not_found: list[str]
    failed: list[str]
    filled_identifiers: list[str]


class UploadHoldingsRequest(BaseModel):
    as_of_date: date
    csv_text: str = Field(min_length=1)

    @field_validator("as_of_date")
    @classmethod
    def _not_future(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("as_of_date cannot be in the future")
        return value


class HoldingRow(BaseModel):
    holding_ticker: str | None = None
    holding_name: str
    weight: float
    cusip: str | None = None
    isin: str | None = None
    country: str | None = None
    asset_category: str | None = None
    issuer_category: str | None = None
    value_usd: float | None = None
    maturity_date: str | None = None
    coupon: float | None = None
    payoff: str | None = None
    sector: str | None = None


class HoldingsPage(BaseModel):
    fund_ticker: str
    as_of_date: str
    source: HoldingsSource
    total: int
    offset: int
    rows: list[HoldingRow]
