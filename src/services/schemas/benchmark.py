"""Pydantic schemas for benchmark endpoints (slice 5)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


class BenchmarkInfo(BaseModel):
    """One row in the benchmark catalogue."""

    name: str
    description: str
    weights: dict[str, float] = Field(
        ..., description="ETF-proxy ticker → weight (should sum to ~1.0)."
    )


class BenchmarkReturnsSeries(BaseModel):
    """Daily and cumulative return series for a benchmark."""

    name: str
    dates: list[date]
    daily_returns: list[float]
    cumulative_returns: list[float] = Field(
        ..., description="Compounded series rebased to 0 at the first date."
    )
    proxies_used: list[str] = Field(
        default_factory=list,
        description="Proxy tickers with at least one price in the window, in recipe order.",
    )
    proxies_missing: list[str] = Field(
        default_factory=list,
        description=(
            "Proxy tickers with no price file. They count as a 0% return at their "
            "full weight, so a non-empty list means the series is not the recipe."
        ),
    )
    proxies_left_out: list[str] = Field(
        default_factory=list,
        description=(
            "Proxy tickers with a price file but no price in the window. They drop "
            "out and the other proxies' weights are scaled up."
        ),
    )


class BenchmarkStats(BaseModel):
    name: str
    period_return: float | None = None
    vol_annualised: float | None = None
    max_drawdown: float | None = None
    proxies_used: list[str] = Field(
        default_factory=list,
        description="Proxy tickers with at least one price in the window, in recipe order.",
    )
    proxies_missing: list[str] = Field(
        default_factory=list,
        description=(
            "Proxy tickers with no price file. They count as a 0% return at their "
            "full weight, so a non-empty list means the series is not the recipe."
        ),
    )
    proxies_left_out: list[str] = Field(
        default_factory=list,
        description=(
            "Proxy tickers with a price file but no price in the window. They drop "
            "out and the other proxies' weights are scaled up."
        ),
    )


class BenchmarkComparison(BaseModel):
    """Overlay a portfolio's daily metrics against a benchmark."""

    portfolio_name: str
    benchmark_name: str
    dates: list[date]
    portfolio_cumulative_returns: list[float | None]
    benchmark_cumulative_returns: list[float | None]
    portfolio_stats: BenchmarkStats
    benchmark_stats: BenchmarkStats
