"""Pydantic schemas for the retirement (wealth) projection."""

from __future__ import annotations

from pydantic import BaseModel, Field


class WealthPreset(BaseModel):
    """Assumptions for the Monte Carlo: per asset type, percent per year."""

    name: str
    description: str = ""
    returns_pct: dict[str, float] = Field(..., description="Expected annual return per asset type, percent.")
    vols_pct: dict[str, float] = Field(..., description="Annual volatility per asset type, percent.")
    correlations: dict[str, dict[str, float]] = Field(
        ..., description="6x6 correlation matrix keyed by asset type, in WEALTH_MC_ASSET_TYPES order.",
    )
