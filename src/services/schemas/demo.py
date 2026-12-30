"""Pydantic schemas for the demo-dataset endpoint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class DemoResetRequest(BaseModel):
    """Body of ``POST /demo/reset``. Requiring JSON makes the request one a
    cross-site page can't send without a CORS preflight, which the API
    doesn't allow."""

    confirm: Literal[True]


class DemoResetResult(BaseModel):
    """What a demo reset rebuilt and what it left in place."""

    portfolios: list[str] = Field(..., description="Portfolios in the rebuilt demo, sorted.")
    metric_days: int = Field(
        ..., description="Distinct dates with daily portfolio metrics after the reset.",
    )
    kept: list[str] = Field(
        default_factory=list,
        description="Files the reset left in place (sector betas), when they exist.",
    )
