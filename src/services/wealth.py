"""Retirement (wealth) projection: contributions until a retirement date, then a
fixed yearly spending amount in today's dollars, grown by inflation.

Annual steps, per asset type (Stock, ETF, Bond, Fund, Cash, CD). Monte Carlo
draws correlated annual returns; the deterministic method uses up to three
periods of fixed returns, so a bad stretch can be placed at retirement.
"""

from __future__ import annotations

from typing import Literal

import numpy as np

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


# ── The yearly model ─────────────────────────────────────────────────────────

_EPS = 1e-6


def _gross_spending(
    amount: float, basis: Literal["after_tax", "before_tax"], tax_rate: float,
) -> float:
    """Before-tax yearly withdrawal for a spending ``amount`` (today's dollars).

    After tax, the portfolio must pay ``amount / (1 - tax_rate)``; before tax,
    it pays ``amount`` as entered.
    """
    if basis == "after_tax":
        return amount / (1.0 - tax_rate)
    return amount


def _run_paths(
    start: np.ndarray,
    returns: np.ndarray,
    *,
    years_to_retirement: int,
    monthly_contribution: float,
    spending_before_tax: float,
    inflation: float,
    rebalance: bool,
) -> np.ndarray:
    """Portfolio totals per path and year, shape ``(n_paths, H + 1)``.

    ``start`` is the value per asset type (``TYPES`` order); ``returns`` holds
    decimal annual returns, shape ``(n_paths, H, len(TYPES))``. Each year:
    apply returns (clipped at -99%, values floored at 0); before retirement add
    ``12 x monthly_contribution`` split by today's mix; after it withdraw
    ``spending_before_tax x (1 + inflation)^(y - 1)`` pro rata, at most what is
    there; then, if ``rebalance``, snap back to today's mix.
    """
    n_paths, horizon, _ = returns.shape
    start = np.asarray(start, dtype=float)
    start_total = float(start.sum())
    weights = start / start_total if start_total > 0 else np.zeros_like(start)

    values = np.tile(start, (n_paths, 1))
    totals = np.empty((n_paths, horizon + 1))
    totals[:, 0] = start_total
    yearly_contribution = 12.0 * monthly_contribution

    for i in range(horizon):
        year = i + 1
        values *= 1.0 + np.maximum(returns[:, i, :], -0.99)
        np.maximum(values, 0.0, out=values)

        if year <= years_to_retirement:
            values += yearly_contribution * weights
        else:
            total = values.sum(axis=1)
            wanted = spending_before_tax * (1.0 + inflation) ** (year - 1)
            taken = np.minimum(wanted, total)
            with np.errstate(divide="ignore", invalid="ignore"):
                keep = np.where(total > 0, (total - taken) / total, 0.0)
            values *= keep[:, None]

        if rebalance:
            values = values.sum(axis=1)[:, None] * weights[None, :]

        totals[:, year] = values.sum(axis=1)

    totals[totals < _EPS] = 0.0
    return totals
