"""Pydantic schemas for the retirement (wealth) projection."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class WealthPreset(BaseModel):
    """Assumptions for the Monte Carlo: per asset type, percent per year."""

    name: str
    description: str = ""
    returns_pct: dict[str, float] = Field(..., description="Expected annual return per asset type, percent.")
    vols_pct: dict[str, float] = Field(..., description="Annual volatility per asset type, percent.")
    correlations: dict[str, dict[str, float]] = Field(
        ..., description="6x6 correlation matrix keyed by asset type, in WEALTH_MC_ASSET_TYPES order.",
    )


# ── Projection request ───────────────────────────────────────────────────────


class WealthPeriod(BaseModel):
    """Deterministic method: years ``start_year``..``end_year`` (1-based,
    inclusive) earn these fixed returns per asset type, percent."""

    start_year: int = Field(..., ge=1)
    end_year: int = Field(..., ge=1)
    returns_pct: dict[str, float]


class WealthProjectionRequest(BaseModel):
    """Settings for ``POST /wealth/projection``. Inputs are percent; the
    spending amount is per year in today's dollars."""

    method: Literal["monte_carlo", "deterministic"]
    years_to_retirement: int = Field(..., ge=0, le=50)
    retirement_years: int = Field(..., ge=1, le=60)
    monthly_contribution: float = Field(0.0, ge=0)
    spending: float = Field(..., ge=0, description="Yearly spending in today's dollars.")
    spending_basis: Literal["after_tax", "before_tax"] = "after_tax"
    tax_rate_pct: float = Field(15.0, ge=0, le=60, description="Approximate flat tax rate on withdrawals.")
    inflation_pct: float = Field(3.0, ge=0, le=20)
    rebalance: bool = True
    num_simulations: Literal[100, 500, 1000, 2000, 5000, 10000] = 2000
    seed: int = 42
    returns_pct: dict[str, float] | None = None
    vols_pct: dict[str, float] | None = None
    correlations: dict[str, dict[str, float]] | None = None
    periods: list[WealthPeriod] | None = Field(None, max_length=3)

    @model_validator(mode="after")
    def _horizon(self) -> "WealthProjectionRequest":
        if self.years_to_retirement + self.retirement_years > 80:
            raise ValueError("Years to retirement plus retirement years must be at most 80.")
        return self


# ── Projection result ────────────────────────────────────────────────────────


class LeftOut(BaseModel):
    """A holding the model leaves out, and why."""

    ticker: str
    account: str
    reason: str


class Bands(BaseModel):
    """Percentiles of the portfolio total per year (deterministic: all equal)."""

    p10: list[float]
    p25: list[float]
    p50: list[float]
    p75: list[float]
    p90: list[float]


class Milestone(BaseModel):
    year_index: int
    calendar_year: int
    p10: float
    p25: float
    p50: float
    p75: float
    p90: float


class SpendingLevel(BaseModel):
    """Outcome at a multiple of the entered spending, on the same return paths."""

    fraction: float
    spending: float = Field(..., description="On the entered basis.")
    spending_before_tax: float
    survival: float
    median_end: float
    p10_end: float
    median_runs_out_year_index: float | None


class WealthProjection(BaseModel):
    """Everything the Retirement screen draws. Values are nominal dollars;
    rates are fractions."""

    years: list[int] = Field(..., description="Year indices 0..H.")
    calendar_years: list[int]
    retirement_index: int = Field(..., description="Index N of the last year before withdrawals.")
    start_by_type: dict[str, float]
    left_out: list[LeftOut]
    spending: float
    spending_before_tax: float = Field(..., description="Yearly before-tax withdrawal, today's dollars.")
    spending_after_tax: float = Field(..., description="Yearly after-tax spending, today's dollars.")
    bands: Bands
    survival: float = Field(..., description="Share of paths with money left at the end.")
    runs_out_year_index: float | None = Field(
        None, description="Median years into retirement when the money runs out, over the paths that run out.",
    )
    runs_out_calendar_year: int | None = None
    value_at_retirement: float = Field(..., description="Median total at the retirement index.")
    first_year_withdrawal: float = Field(..., description="First retirement year's before-tax withdrawal, nominal.")
    first_year_rate: float | None = Field(
        ..., description="first_year_withdrawal / value_at_retirement; None when that value is 0.",
    )
    milestones: list[Milestone]
    comparison: list[SpendingLevel] = Field(default_factory=list, description="Monte Carlo only.")
    correlations_adjusted: bool = False
