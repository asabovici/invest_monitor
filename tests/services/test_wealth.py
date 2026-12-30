"""Tests for src/services/wealth.py: presets, the yearly model and the projection."""

import math

import numpy as np
import pytest

from src.scenarios import WEALTH_MC_ASSET_TYPES, WEALTH_MC_PRESETS
from src.services import wealth


def test_presets_start_with_the_default():
    ps = wealth.list_presets()
    assert ps[0].name == "Default (forward-looking)"
    assert ps[0].returns_pct == {"Stock": 8.0, "ETF": 7.0, "Bond": 3.5, "Fund": 6.0, "Cash": 4.5, "CD": 4.5}
    assert ps[0].vols_pct == {"Stock": 18.0, "ETF": 14.0, "Bond": 5.0, "Fund": 11.0, "Cash": 0.5, "CD": 0.0}
    assert [p.name for p in ps[1:]] == list(WEALTH_MC_PRESETS)
    for p in ps:
        assert list(p.correlations) == WEALTH_MC_ASSET_TYPES
        assert all(p.correlations[t][t] == 1.0 for t in WEALTH_MC_ASSET_TYPES)


# ── The yearly model ─────────────────────────────────────────────────────────

from src.services.wealth import _gross_spending, _run_paths  # noqa: E402


def vec(**by_type):
    return np.array([float(by_type.get(t, 0.0)) for t in WEALTH_MC_ASSET_TYPES])


def stock(v):
    return vec(Stock=v)


def R(stock_return, H):
    """One path, Stock returns `stock_return` every year, every other type 0."""
    r = np.zeros((1, H, len(WEALTH_MC_ASSET_TYPES)))
    r[:, :, 0] = stock_return
    return r


def test_contributions_then_spending():
    t = _run_paths(stock(100_000), R(0.10, H=3), years_to_retirement=1, monthly_contribution=1000,
                   spending_before_tax=10_000, inflation=0.0, rebalance=False)
    assert t[0].tolist() == pytest.approx([100_000, 122_000, 124_200, 126_620])


def test_spending_grows_with_inflation_from_today():
    t = _run_paths(stock(100_000), R(0.0, H=2), years_to_retirement=1, monthly_contribution=0,
                   spending_before_tax=20_000, inflation=0.10, rebalance=False)
    assert t[0].tolist() == pytest.approx([100_000, 100_000, 78_000])  # W_2 = 20,000 x 1.1


def test_runs_out_and_stays_at_zero():
    t = _run_paths(stock(10_000), R(0.0, H=3), years_to_retirement=0, monthly_contribution=0,
                   spending_before_tax=4_000, inflation=0.0, rebalance=False)
    assert t[0].tolist() == pytest.approx([10_000, 6_000, 2_000, 0])


def test_rebalance_snaps_back_to_todays_mix():
    start = vec(Stock=50_000, Bond=50_000)
    r = R(1.0, H=2)  # Stock doubles each year, Bond flat
    kw = dict(years_to_retirement=2, monthly_contribution=0, spending_before_tax=0, inflation=0.0)
    on = _run_paths(start, r, rebalance=True, **kw)
    off = _run_paths(start, r, rebalance=False, **kw)
    assert on[0, -1] == pytest.approx(225_000)
    assert off[0, -1] == pytest.approx(250_000)


def test_contributions_follow_todays_mix():
    start = vec(Stock=75_000, Bond=25_000)
    r = np.zeros((1, 2, 6))
    r[:, 1, 0] = 1.0  # Stock doubles in year 2 only
    t = _run_paths(start, r, years_to_retirement=2, monthly_contribution=1000, spending_before_tax=0,
                   inflation=0.0, rebalance=False)
    # Year 1: +12,000 split 75/25 -> Stock 84,000. Year 2: Stock 168,000, Bond 28,000, +12,000.
    assert t[0, -1] == pytest.approx(168_000 + 28_000 + 12_000)


def test_returns_below_minus_99_percent_are_clipped():
    t = _run_paths(stock(100), R(-5.0, H=1), years_to_retirement=1, monthly_contribution=0,
                   spending_before_tax=0, inflation=0.0, rebalance=False)
    assert t[0, -1] == pytest.approx(1.0)


def test_gross_spending():
    assert _gross_spending(48_000, "after_tax", 0.15) == pytest.approx(56_470.588, rel=1e-6)
    assert _gross_spending(48_000, "before_tax", 0.15) == 48_000
