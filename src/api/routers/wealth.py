"""HTTP routes for the retirement (wealth) projection."""

from __future__ import annotations

from fastapi import APIRouter

from src.services import wealth as wealth_service
from src.services.schemas.wealth import WealthPreset

router = APIRouter(prefix="/wealth", tags=["wealth"])


@router.get("/presets", response_model=list[WealthPreset])
def list_presets() -> list[WealthPreset]:
    """The forward-looking default, then the historical regime presets, each
    with returns, volatilities and the full correlation matrix."""
    return wealth_service.list_presets()
