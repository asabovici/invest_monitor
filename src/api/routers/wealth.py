"""HTTP routes for the retirement (wealth) projection."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from src.api.deps import data_dir_dep
from src.services import wealth as wealth_service
from src.services.schemas.wealth import WealthPreset, WealthProjection, WealthProjectionRequest

router = APIRouter(prefix="/wealth", tags=["wealth"])


@router.get("/presets", response_model=list[WealthPreset])
def list_presets() -> list[WealthPreset]:
    """The forward-looking default, then the historical regime presets, each
    with returns, volatilities and the full correlation matrix."""
    return wealth_service.list_presets()


@router.post("/projection", response_model=WealthProjection)
def project(
    body: WealthProjectionRequest,
    data_dir: Annotated[str, Depends(data_dir_dep)],
    portfolio: Annotated[
        str | None, Query(description="Scope to one portfolio; omit for all.")
    ] = None,
    group: Annotated[
        str | None,
        Query(description="Scope to one portfolio group; omit for all. Not with `portfolio`."),
    ] = None,
) -> WealthProjection:
    """Contributions until retirement, then a fixed yearly spending amount in
    today's dollars (grown by inflation, grossed up for a flat tax rate), by
    Monte Carlo or deterministic periods. Up to 10,000 runs x 80 years: rate
    limited like ``/risk``."""
    return wealth_service.project(data_dir, body, portfolio=portfolio, group=group)
