"""Pydantic schemas for the security master (``/assets``)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from src.identifiers import normalise_cusip, normalise_edgar_id, normalise_isin
from src.models import AssetType
from src.services.tickers import Ticker

# How many times a year an asset pays; Streamlit offers exactly these.
PaymentFrequency = Literal[1, 2, 4, 12]


def _not_blank(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("name is required")
    return value


def _strip_currency(value):
    """Strip padding so ``" EUR "`` is stored as ``EUR`` and ``"   "`` is refused (min_length)."""
    return value.strip() if isinstance(value, str) else value


def _identifier(normalise):
    """Validator factory: ``""`` passes through ("clear"), anything else is normalised."""
    def check(value: str | None) -> str | None:
        if value is None or not value.strip():
            return None if value is None else ""
        return normalise(value)
    return check


class AssetRow(BaseModel):
    """One asset in the security master.

    ``income_rate`` is dollars per share per payment for Stock, ETF, Fund
    and Crypto, and an annual percent for Bond, CD and Cash.
    """

    ticker: str
    name: str
    asset_type: str
    currency: str
    sector: str
    income_rate: float
    payment_frequency: int
    cusip: str | None
    isin: str | None
    edgar_id: str | None


class AssetList(BaseModel):
    assets: list[AssetRow]


class CreateAssetRequest(BaseModel):
    """Body for ``POST /assets``. The ticker is stored upper-cased."""

    ticker: Ticker
    name: str
    asset_type: AssetType
    currency: str = Field("USD", min_length=1, max_length=8)
    sector: str = ""
    income_rate: float = Field(0.0, ge=0, le=10000, allow_inf_nan=False)
    payment_frequency: PaymentFrequency = 1
    cusip: str | None = None
    isin: str | None = None
    edgar_id: str | None = None

    _name = field_validator("name")(_not_blank)
    _currency = field_validator("currency", mode="before")(_strip_currency)
    _cusip = field_validator("cusip")(_identifier(normalise_cusip))
    _isin = field_validator("isin")(_identifier(normalise_isin))
    _edgar_id = field_validator("edgar_id")(_identifier(normalise_edgar_id))


class UpdateAssetRequest(BaseModel):
    """Body for ``PATCH /assets/{ticker}``. Send only what changes.

    The ticker is the key and cannot change.
    """

    name: str | None = None
    asset_type: AssetType | None = None
    currency: str | None = Field(None, min_length=1, max_length=8)
    sector: str | None = None
    income_rate: float | None = Field(None, ge=0, le=10000, allow_inf_nan=False)
    payment_frequency: PaymentFrequency | None = None
    cusip: str | None = None
    isin: str | None = None
    edgar_id: str | None = None

    _name = field_validator("name")(_not_blank)
    _currency = field_validator("currency", mode="before")(_strip_currency)
    _cusip = field_validator("cusip")(_identifier(normalise_cusip))
    _isin = field_validator("isin")(_identifier(normalise_isin))
    _edgar_id = field_validator("edgar_id")(_identifier(normalise_edgar_id))

    @model_validator(mode="after")
    def _something_to_change(self) -> "UpdateAssetRequest":
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        # Leave a field out to keep it. An explicit null is not "keep": it would
        # blank a name or fail on a type, so it is refused.
        nulled = sorted(f for f in self.model_fields_set if getattr(self, f) is None)
        # "" clears an identifier; a null is refused like every other field.
        if nulled:
            raise ValueError(f"{', '.join(nulled)} cannot be null; leave the field out to keep it")
        return self
