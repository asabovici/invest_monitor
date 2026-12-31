"""Retirement (wealth) projection: contributions until a retirement date, then a
fixed yearly spending amount in today's dollars, grown by inflation.

Annual steps, per asset type (Stock, ETF, Bond, Fund, Cash, CD). Monte Carlo
draws correlated annual returns; the deterministic method uses up to three
periods of fixed returns, so a bad stretch can be placed at retirement.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Literal

import numpy as np
import pandas as pd

from src.scenarios import (
    DEFAULT_ASSET_CORRELATIONS,
    WEALTH_DEFAULT_RETURNS,
    WEALTH_DEFAULT_VOLS,
    WEALTH_MC_ASSET_TYPES,
    WEALTH_MC_PRESETS,
)
from src.services._db import _get_db
from src.services.dashboard import get_snapshot
from src.services.schemas.wealth import (
    Bands,
    LeftOut,
    Milestone,
    SpendingLevel,
    WealthPreset,
    WealthProjection,
    WealthProjectionRequest,
)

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


# ── Projection ───────────────────────────────────────────────────────────────

_PERCENTILES = (10, 25, 50, 75, 90)
_MILESTONES = (5, 10, 15, 20, 30, 40, 50)
_COMPARISON = (0.8, 0.9, 1.0, 1.1, 1.2)


def _by_type(values: dict[str, float] | None, what: str) -> np.ndarray:
    if values is None:
        raise ValueError(f"Monte Carlo needs {what}.")
    missing = [t for t in TYPES if t not in values]
    if missing:
        raise ValueError(f"Missing asset type(s) in {what}: {', '.join(missing)}.")
    return np.array([float(values[t]) for t in TYPES]) / 100.0


def _correlation_matrix(corr: dict[str, dict[str, float]] | None) -> np.ndarray:
    if corr is None:
        raise ValueError("Monte Carlo needs correlations.")
    missing = [t for t in TYPES if t not in corr or any(u not in corr[t] for u in TYPES)]
    if missing:
        raise ValueError(f"Missing asset type(s) in correlations: {', '.join(missing)}.")
    c = np.array([[float(corr[a][b]) for b in TYPES] for a in TYPES])
    c = (c + c.T) / 2.0
    np.fill_diagonal(c, 1.0)
    return np.clip(c, -1.0, 1.0)


def _monte_carlo_returns(req: WealthProjectionRequest, horizon: int) -> tuple[np.ndarray, bool]:
    """Correlated annual returns, shape (runs, horizon, types), and whether the
    covariance had to be nudged onto the positive semi-definite cone."""
    mu = _by_type(req.returns_pct, "returns_pct")
    sigma = _by_type(req.vols_pct, "vols_pct")
    if (sigma < 0).any():
        raise ValueError("Volatilities must be zero or more.")
    cov = _correlation_matrix(req.correlations) * np.outer(sigma, sigma)
    eigvals, eigvecs = np.linalg.eigh(cov)
    adjusted = bool((eigvals < -1e-12).any())
    if adjusted:
        eigvals = np.clip(eigvals, 1e-10, None)
        cov = (eigvecs * eigvals) @ eigvecs.T
    rng = np.random.default_rng(req.seed)
    draws = rng.multivariate_normal(mu, cov, size=(req.num_simulations, horizon))
    return draws, adjusted


def _deterministic_returns(req: WealthProjectionRequest, horizon: int) -> np.ndarray:
    """One path of fixed returns from the periods, which must cover 1..horizon
    exactly once."""
    if not req.periods:
        raise ValueError("The deterministic method needs at least one period.")
    covered = np.zeros(horizon + 1, dtype=int)
    rows = np.zeros((1, horizon, len(TYPES)))
    for period in req.periods:
        if period.end_year < period.start_year:
            raise ValueError(f"Period {period.start_year}-{period.end_year} ends before it starts.")
        if period.end_year > horizon:
            raise ValueError(f"Period {period.start_year}-{period.end_year} runs past year {horizon}.")
        missing = [t for t in TYPES if t not in period.returns_pct]
        if missing:
            raise ValueError(f"Missing asset type(s) in a period's returns: {', '.join(missing)}.")
        r = np.array([float(period.returns_pct[t]) for t in TYPES]) / 100.0
        covered[period.start_year:period.end_year + 1] += 1
        rows[0, period.start_year - 1:period.end_year, :] = r
    if (covered[1:] > 1).any():
        years = np.flatnonzero(covered > 1)
        raise ValueError(f"Periods overlap in years {years[0]}–{years[-1]}.")
    gaps = np.flatnonzero(covered[1:] == 0) + 1
    if gaps.size:
        raise ValueError(f"No period covers years {gaps[0]}–{gaps[-1]}.")
    return rows


def _scope_accounts(data_dir: str, portfolio: str | None, group: str | None) -> set[str] | None:
    if portfolio is not None:
        return {portfolio}
    if group is not None:
        from src.services.groups import group_members

        return set(group_members(data_dir, group))
    return None


def _starting_values(
    data_dir: str, portfolio: str | None, group: str | None,
) -> tuple[np.ndarray, list[LeftOut]]:
    """Value per asset type from the scope's priced holdings, typed by the
    security master (the snapshot files types outside its buckets as Stock)."""
    snap = get_snapshot(data_dir, portfolio=portfolio, group=group)
    assets = _get_db(data_dir).get_all_assets()
    real_type = dict(zip(assets["ticker"], assets["asset_type"])) if not assets.empty else {}

    start = np.zeros(len(TYPES))
    left_out: list[LeftOut] = []
    for h in snap.holdings:
        atype = str(real_type.get(h.ticker, h.asset_type))
        if atype not in TYPES:
            left_out.append(LeftOut(ticker=h.ticker, account=h.account,
                                    reason=f"type {atype} is not modelled"))
            continue
        start[TYPES.index(atype)] += h.market_value

    if snap.unpriced:
        positions = pd.read_parquet(os.path.join(data_dir, "positions.parquet"))
        accounts = _scope_accounts(data_dir, portfolio, group)
        if accounts is not None:
            positions = positions[positions["portfolio_name"].isin(accounts)]
        for _, row in positions[positions["ticker"].isin(snap.unpriced)].iterrows():
            left_out.append(LeftOut(ticker=str(row["ticker"]), account=str(row["portfolio_name"]),
                                    reason="no price"))
    left_out.sort(key=lambda x: (x.account, x.ticker))

    if start.sum() <= 0:
        raise ValueError("No holdings with a price and a modelled type in this scope.")
    return start, left_out


def _runs_out(totals: np.ndarray, retirement_index: int) -> np.ndarray:
    """Years into retirement (1-based) when each path first hits zero; NaN if
    it never does."""
    in_retirement = totals[:, retirement_index + 1:] <= _EPS
    hit = in_retirement.any(axis=1)
    first = in_retirement.argmax(axis=1) + 1.0
    return np.where(hit, first, np.nan)


def _median_or_none(values: np.ndarray) -> float | None:
    values = values[~np.isnan(values)]
    return float(np.median(values)) if values.size else None


def project(
    data_dir: str,
    req: WealthProjectionRequest,
    portfolio: str | None = None,
    group: str | None = None,
) -> WealthProjection:
    """Contributions until retirement, then fixed spending, for the scope.

    Raises:
        ValueError: unknown scope, both scopes, nothing to model, or settings
            missing or inconsistent for the chosen method.
    """
    n = req.years_to_retirement
    horizon = n + req.retirement_years

    if req.method == "monte_carlo":
        returns, adjusted = _monte_carlo_returns(req, horizon)
    else:
        returns, adjusted = _deterministic_returns(req, horizon), False

    start, left_out = _starting_values(data_dir, portfolio, group)

    tax = req.tax_rate_pct / 100.0
    inflation = req.inflation_pct / 100.0
    gross = _gross_spending(req.spending, req.spending_basis, tax)

    def run(spending_before_tax: float) -> np.ndarray:
        return _run_paths(
            start, returns,
            years_to_retirement=n,
            monthly_contribution=req.monthly_contribution,
            spending_before_tax=spending_before_tax,
            inflation=inflation,
            rebalance=req.rebalance,
        )

    totals = run(gross)
    pct = {p: np.percentile(totals, p, axis=0) for p in _PERCENTILES}
    final = totals[:, -1]
    runs_out = _runs_out(totals, n)
    median_runs_out = _median_or_none(runs_out)
    this_year = date.today().year

    value_at_retirement = float(np.median(totals[:, n]))
    first_year_withdrawal = gross * (1.0 + inflation) ** n

    milestone_years = sorted({y for y in _MILESTONES if y <= horizon} | {n})
    milestones = [
        Milestone(year_index=y, calendar_year=this_year + y,
                  **{f"p{p}": float(pct[p][y]) for p in _PERCENTILES})
        for y in milestone_years
    ]

    comparison: list[SpendingLevel] = []
    if req.method == "monte_carlo":
        for fraction in _COMPARISON:
            level_gross = gross * fraction
            level = totals if fraction == 1.0 else run(level_gross)
            end = level[:, -1]
            comparison.append(SpendingLevel(
                fraction=fraction,
                spending=req.spending * fraction,
                spending_before_tax=level_gross,
                survival=float((end > _EPS).mean()),
                median_end=float(np.median(end)),
                p10_end=float(np.percentile(end, 10)),
                median_runs_out_year_index=_median_or_none(_runs_out(level, n)),
            ))

    return WealthProjection(
        years=list(range(horizon + 1)),
        calendar_years=[this_year + y for y in range(horizon + 1)],
        retirement_index=n,
        start_by_type={t: float(v) for t, v in zip(TYPES, start)},
        left_out=left_out,
        spending=req.spending,
        spending_before_tax=gross,
        spending_after_tax=gross * (1.0 - tax),
        bands=Bands(**{f"p{p}": [float(v) for v in pct[p]] for p in _PERCENTILES}),
        survival=float((final > _EPS).mean()),
        runs_out_year_index=median_runs_out,
        runs_out_calendar_year=(this_year + n + int(round(median_runs_out))
                                if median_runs_out is not None else None),
        value_at_retirement=value_at_retirement,
        first_year_withdrawal=first_year_withdrawal,
        first_year_rate=(first_year_withdrawal / value_at_retirement
                         if value_at_retirement > 0 else None),
        milestones=milestones,
        comparison=comparison,
        correlations_adjusted=adjusted,
    )
