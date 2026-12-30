"""Retirement (wealth) projection: contributions until a retirement date, then a
fixed yearly spending amount in today's dollars, grown by inflation.

Annual steps, per asset type (Stock, ETF, Bond, Fund, Cash, CD). Monte Carlo
draws correlated annual returns; the deterministic method uses up to three
periods of fixed returns, so a bad stretch can be placed at retirement.
"""

from __future__ import annotations

from src.scenarios import (
    DEFAULT_ASSET_CORRELATIONS,
    WEALTH_DEFAULT_RETURNS,
    WEALTH_DEFAULT_VOLS,
    WEALTH_MC_ASSET_TYPES,
    WEALTH_MC_PRESETS,
)
from src.services.schemas.wealth import WealthPreset

TYPES: list[str] = list(WEALTH_MC_ASSET_TYPES)
DEFAULT_PRESET = "Default (forward-looking)"


def _ordered_matrix(corr: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    return {a: {b: float(corr[a][b]) for b in TYPES} for a in TYPES}


def list_presets() -> list[WealthPreset]:
    """The forward-looking default first, then the historical regimes."""
    presets = [WealthPreset(
        name=DEFAULT_PRESET,
        description="Forward-looking long-run assumptions.",
        returns_pct=dict(WEALTH_DEFAULT_RETURNS),
        vols_pct=dict(WEALTH_DEFAULT_VOLS),
        correlations=_ordered_matrix(DEFAULT_ASSET_CORRELATIONS),
    )]
    for name, p in WEALTH_MC_PRESETS.items():
        presets.append(WealthPreset(
            name=name,
            description=str(p.get("description", "")),
            returns_pct={t: float(p["returns"][t]) for t in TYPES},
            vols_pct={t: float(p["vols"][t]) for t in TYPES},
            correlations=_ordered_matrix(p["correlations"]),
        ))
    return presets
