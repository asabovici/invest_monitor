"""SEC EDGAR access for fund holdings: N-PORT filings through edgartools."""

from __future__ import annotations

import os
from dataclasses import dataclass

import pandas as pd

from src.identifiers import clean_identifier


def edgar_identity() -> str:
    """The SEC User-Agent identity ("Name email") from ``EDGAR_IDENTITY``."""
    value = os.environ.get("EDGAR_IDENTITY", "").strip()
    if not value:
        raise ValueError(
            'EDGAR_IDENTITY is not set. Add a line EDGAR_IDENTITY="Your Name you@example.com" '
            "to .env and restart the API."
        )
    return value


@dataclass
class NportSnapshot:
    as_of_date: str
    filing_id: str
    series_id: str
    holdings: pd.DataFrame


def _text(value: object) -> str | None:
    return clean_identifier(value)


def _number(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.astype(object).where(series.notna(), None), errors="coerce")


def _optional_float(value: object) -> float | None:
    return None if pd.isna(value) else float(value)


def _iso_date(value: object) -> str | None:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    try:
        return pd.Timestamp(value).date().isoformat()
    except (ValueError, TypeError):
        return None


def nport_to_holdings(raw: pd.DataFrame) -> pd.DataFrame:
    """Map edgartools' ``investment_data()`` frame onto the fund-holdings columns."""
    def col(name: str) -> pd.Series:
        return raw[name] if name in raw.columns else pd.Series([None] * len(raw), index=raw.index)

    ticker = col("ticker").map(_text).map(lambda v: v.upper() if v else None)
    category = col("asset_category").map(_text)
    out = pd.DataFrame({
        "holding_ticker": ticker,
        "holding_name": col("name").map(lambda v: "" if _text(v) is None else _text(v)),
        "cusip": col("cusip").map(clean_identifier),
        "isin": col("isin").map(clean_identifier),
        "lei": col("lei").map(clean_identifier),
        "value_usd": _number(col("value_usd")).astype(float),
        "weight": (_number(col("pct_value")) / 100).astype(float),
        "asset_category": category,
        "asset_type": category,
        "issuer_category": col("issuer_category").map(_text),
        "country": col("investment_country").map(_text),
        "currency": col("currency_code").map(_text),
        "payoff": col("payoff_profile").map(_text),
        "is_derivative": col("is_derivative").map(_text),
        "maturity_date": col("maturity_date").map(_iso_date),
        "coupon": _number(col("annualized_rate")).astype(float),
        "sector": "",
    }, index=raw.index).reset_index(drop=True)
    out["coupon"] = out["coupon"].astype(object).where(out["coupon"].notna(), None)
    return out


class EdgarClient:
    """Fetches the latest N-PORT report for a fund. Built lazily: it sets the SEC identity."""

    def __init__(self, identity: str | None = None) -> None:
        from edgar import set_identity

        set_identity(identity or edgar_identity())

    def fetch_latest(self, ticker: str, edgar_id: str | None = None) -> NportSnapshot | None:
        from edgar import Fund
        from edgar.exceptions import CompanyNotFoundError

        try:
            report = Fund(edgar_id or ticker).get_latest_report()
        except CompanyNotFoundError:
            return None
        if report is None:
            return None
        if edgar_id and str(report.series_id).upper() != edgar_id.upper():
            raise ValueError(
                f"EDGAR returned series {report.series_id} for {ticker}, but its EDGAR id is {edgar_id}"
            )
        return NportSnapshot(
            as_of_date=_iso_date(report.reporting_period) or str(report.reporting_period),
            filing_id=str(report.filing.accession_no),
            series_id=str(report.series_id),
            holdings=nport_to_holdings(report.investment_data()),
        )
