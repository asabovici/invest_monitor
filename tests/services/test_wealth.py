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


# ── project() ────────────────────────────────────────────────────────────────

from src.services.schemas.wealth import WealthPeriod, WealthProjectionRequest  # noqa: E402

DEMO = "data_demo"
DEFAULT = wealth.list_presets()[0]


def mc_request(spending, vols=None, corr_overrides=None, n=15, m=30, basis="after_tax", **kw):
    corr = {a: dict(row) for a, row in DEFAULT.correlations.items()}
    for (a, b), v in (corr_overrides or {}).items():
        corr[a][b] = corr[b][a] = float(v)
    return WealthProjectionRequest(
        method="monte_carlo", years_to_retirement=n, retirement_years=m, spending=spending,
        spending_basis=basis, returns_pct=dict(DEFAULT.returns_pct),
        vols_pct={t: float(vols) for t in WEALTH_MC_ASSET_TYPES} if vols is not None else dict(DEFAULT.vols_pct),
        correlations=corr, **kw,
    )


def det_request(spending=0.0, basis="after_tax", n=15, m=30, monthly=0.0, inflation_pct=3.0, periods=None):
    spans = periods or [(1, n + m)]
    return WealthProjectionRequest(
        method="deterministic", years_to_retirement=n, retirement_years=m, spending=spending,
        spending_basis=basis, monthly_contribution=monthly, inflation_pct=inflation_pct,
        periods=[WealthPeriod(start_year=a, end_year=b, returns_pct=dict(DEFAULT.returns_pct)) for a, b in spans],
    )


def test_demo_cds_count_as_cd():
    p = wealth.project(DEMO, mc_request(spending=0, num_simulations=100), portfolio="Demo Cash & CDs")
    assert p.start_by_type["CD"] == pytest.approx(80_000)
    assert p.start_by_type["Stock"] == 0


def test_same_seed_same_answer_and_more_spending_survives_less():
    a = wealth.project(DEMO, mc_request(spending=20_000))
    assert a == wealth.project(DEMO, mc_request(spending=20_000))
    assert [lvl.fraction for lvl in a.comparison] == [0.8, 0.9, 1.0, 1.1, 1.2]
    surv = [lvl.survival for lvl in a.comparison]
    assert surv == sorted(surv, reverse=True)
    assert a.comparison[2].survival == a.survival


def test_zero_volatility_monte_carlo_matches_deterministic():
    mc = wealth.project(DEMO, mc_request(spending=10_000, vols=0, num_simulations=100))
    det = wealth.project(DEMO, det_request(spending=10_000))
    assert mc.bands.p50 == pytest.approx(det.bands.p50)
    assert det.comparison == []


def test_first_year_rate_uses_the_inflated_withdrawal():
    p = wealth.project(DEMO, det_request(spending=10_000, basis="before_tax", n=15, inflation_pct=3))
    assert p.first_year_withdrawal == pytest.approx(10_000 * 1.03 ** 15)
    assert p.first_year_rate == pytest.approx(p.first_year_withdrawal / p.value_at_retirement)
    assert p.value_at_retirement == pytest.approx(p.bands.p50[15])


def test_after_tax_spending_is_grossed_up():
    p = wealth.project(DEMO, det_request(spending=8_500, basis="after_tax"))
    assert p.spending_before_tax == pytest.approx(10_000)
    assert p.spending_after_tax == pytest.approx(8_500)


def test_spending_beyond_the_portfolio_runs_out_cleanly():  # review focus 1
    p = wealth.project(DEMO, det_request(spending=10_000_000, basis="before_tax", n=0, m=5))
    assert p.survival == 0
    assert p.runs_out_year_index == 1
    assert p.runs_out_calendar_year == p.calendar_years[0] + 1
    assert min(p.bands.p50) >= 0 and all(math.isfinite(v) for v in p.bands.p50)


def test_retire_now_has_no_contributions():  # review focus 2
    with_c = wealth.project(DEMO, det_request(spending=1_000, basis="before_tax", n=0, monthly=5_000))
    without = wealth.project(DEMO, det_request(spending=1_000, basis="before_tax", n=0, monthly=0))
    assert with_c.bands.p50 == pytest.approx(without.bands.p50)
    assert with_c.value_at_retirement == pytest.approx(sum(with_c.start_by_type.values()))
    assert with_c.first_year_withdrawal == pytest.approx(1_000)


def test_non_psd_matrix_is_adjusted():  # review focus 3
    p = wealth.project(DEMO, mc_request(spending=0, num_simulations=100, corr_overrides={
        ("Stock", "ETF"): 1, ("ETF", "Bond"): 1, ("Stock", "Bond"): -1}))
    assert p.correlations_adjusted
    assert not wealth.project(DEMO, mc_request(spending=0, num_simulations=100)).correlations_adjusted


def test_nothing_priced_is_refused(tmp_path):  # review focus 4
    from src import demo

    d = str(tmp_path / "data_demo")
    demo.seed(d, with_prices=False)
    with pytest.raises(ValueError, match="No holdings with a price"):
        wealth.project(d, mc_request(spending=0, num_simulations=100), portfolio="Demo Brokerage")


def test_unpriced_holdings_are_named(tmp_path):
    from src import demo

    d = str(tmp_path / "data_demo")
    demo.seed(d, with_prices=False)
    p = wealth.project(d, mc_request(spending=0, num_simulations=100))
    named = {(x.ticker, x.reason) for x in p.left_out}
    assert ("ACME", "no price") in named


def test_gapped_periods_are_refused():  # review focus 5
    with pytest.raises(ValueError, match="years 6–10"):
        wealth.project(DEMO, det_request(periods=[(1, 5), (11, 45)]))


def test_overlapping_periods_are_refused():
    with pytest.raises(ValueError, match="overlap"):
        wealth.project(DEMO, det_request(periods=[(1, 10), (8, 45)]))


def test_milestones_include_retirement_year():
    p = wealth.project(DEMO, det_request(spending=0, n=12, m=30))
    assert [m.year_index for m in p.milestones] == [5, 10, 12, 15, 20, 30, 40]
