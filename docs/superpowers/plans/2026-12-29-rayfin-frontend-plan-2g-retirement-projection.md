# Retirement Projection Implementation Plan (plan 2g)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Retirement screen that tests whether the scope's holdings survive contributions-then-spending, by
Monte Carlo or deterministic periods, with a flat tax rate.

**Architecture:** A framework-free `src/services/wealth.py` holds presets, the yearly model and the projection
(scope → starting values by real asset type → paths → outcomes). `GET /wealth/presets` and
`POST /wealth/projection` expose it. A new `views/Retirement.tsx` draws the result with a new band chart.

**Tech Stack:** Python 3.12, numpy, pandas, FastAPI, pydantic; React 19 + TypeScript, hand-built SVG.

**Spec:** `docs/superpowers/specs/2026-12-29-retirement-projection-design.md`

## Global Constraints

- Asset types, in this order everywhere: `["Stock", "ETF", "Bond", "Fund", "Cash", "CD"]`
  (`src.scenarios.WEALTH_MC_ASSET_TYPES`).
- Default returns % Stock 8, ETF 7, Bond 3.5, Fund 6, Cash 4.5, CD 4.5; vols % 18, 14, 5, 11, 0.5, 0; correlations
  `DEFAULT_ASSET_CORRELATIONS`.
- Limits: years to retirement 0–50, retirement years 1–60, total years ≤ 80, tax 0–60%, inflation 0–20%, runs one of
  100, 500, 1000, 2000, 5000, 10000; seed default 42.
- Inputs in percent (as the presets are); rates in responses (survival, first-year rate) as fractions 0–1.
- A holding's type comes from the security master, never `Holding.asset_type` (the snapshot files CDs as Stock).
- Service layer: no fastapi imports; `ValueError` phrasing per `src/services/CLAUDE.md`. No financial maths in TS.
- Streamlit (`src/app.py`) is not changed.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Spending larger than the portfolio can pay in year 1 of retirement: path goes to 0 and stays there, survival 0,
   run-out year reported, no negative values or NaN in bands.
2. `years_to_retirement = 0`: value at retirement is today's value, the first withdrawal is `G` (no inflation yet),
   and no contributions are added even if a monthly amount is set.
3. A user-edited correlation matrix that is not positive semi-definite: projection still runs, `correlations_adjusted`
   is true and the screen says so.
4. A scope whose holdings are all unpriced or of other types: a 400 naming why, not a 500 or an all-zero chart.
5. Deterministic periods that leave a gap or overlap after the user changes the horizon: a 400 that says which years,
   and the screen re-splits periods when N or M changes so it doesn't send such a request.

---

### Task 1: Presets endpoint

**Files:**
- Modify: `src/scenarios.py` (add `WEALTH_DEFAULT_RETURNS`, `WEALTH_DEFAULT_VOLS`, values above)
- Create: `src/services/wealth.py`, `src/services/schemas/wealth.py`, `src/api/routers/wealth.py`
- Modify: `src/api/main.py`, `web/packages/frontend/vite.config.ts` (add `'/wealth'`), `src/services/CLAUDE.md`,
  `src/api/CLAUDE.md`
- Test: `tests/services/test_wealth.py`, `tests/api/test_wealth.py` (new)

**Interfaces:**
- Produces: `WealthPreset(name: str, description: str, returns_pct: dict[str, float], vols_pct: dict[str, float],
  correlations: dict[str, dict[str, float]])`; `list_presets() -> list[WealthPreset]`;
  `DEFAULT_PRESET = "Default (forward-looking)"`; `GET /wealth/presets` → `list[WealthPreset]`.

- [ ] **Step 1: Failing tests**

```python
def test_presets_start_with_the_default():
    ps = wealth.list_presets()
    assert ps[0].name == "Default (forward-looking)"
    assert ps[0].returns_pct == {"Stock": 8.0, "ETF": 7.0, "Bond": 3.5, "Fund": 6.0, "Cash": 4.5, "CD": 4.5}
    assert [p.name for p in ps[1:]] == list(WEALTH_MC_PRESETS)
    for p in ps:
        assert list(p.correlations) == WEALTH_MC_ASSET_TYPES
        assert all(p.correlations[t][t] == 1.0 for t in WEALTH_MC_ASSET_TYPES)

# api
def test_get_presets(client):
    r = client.get("/wealth/presets"); assert r.status_code == 200 and len(r.json()) == 7
```

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_wealth.py tests/api/test_wealth.py -q`
  — Expected: FAIL (import error).
- [ ] **Step 3: Implement** the constants, schema, `list_presets`, router (`prefix="/wealth"`, no data-dir), mount,
  proxy entry, CLAUDE.md rows.
- [ ] **Step 4: Run** the Step 2 command plus `tests/test_frontend_proxy.py` — Expected: PASS.
- [ ] **Step 5: Commit** `feat: GET /wealth/presets`.

### Task 2: The yearly model

**Files:** Modify `src/services/wealth.py`; Test `tests/services/test_wealth.py`

**Interfaces:**
- Produces (module-private, tested directly):
  `_run_paths(start: np.ndarray, returns: np.ndarray, *, years_to_retirement: int, monthly_contribution: float,
  spending_before_tax: float, inflation: float, rebalance: bool) -> np.ndarray` — `start` shape `(6,)` in type order;
  `returns` shape `(n_paths, H, 6)` as decimals; returns totals `(n_paths, H + 1)`. Steps per year exactly as the
  spec's "Each year y" (returns, clip −0.99 and ≥0; contribution `12 × monthly` split by start weights if `y ≤ N`;
  withdraw `min(G × (1+inflation)^(y−1), total)` pro rata if `y > N`; rebalance to start weights if on).
- `_gross_spending(amount: float, basis: Literal["after_tax", "before_tax"], tax_rate: float) -> float`.

- [ ] **Step 1: Failing tests** (one path; `R(v)` builds `returns` with Stock = v every year, others 0)

```python
def test_contributions_then_spending():
    t = _run_paths(stock(100_000), R(0.10, H=3), years_to_retirement=1, monthly_contribution=1000,
                   spending_before_tax=10_000, inflation=0.0, rebalance=False)
    assert t[0].tolist() == pytest.approx([100_000, 122_000, 124_200, 126_620])

def test_spending_grows_with_inflation_from_today():
    t = _run_paths(stock(100_000), R(0.0, H=2), years_to_retirement=1, monthly_contribution=0,
                   spending_before_tax=20_000, inflation=0.10, rebalance=False)
    assert t[0].tolist() == pytest.approx([100_000, 100_000, 78_000])   # W_2 = 20,000 × 1.1

def test_runs_out_and_stays_at_zero():
    t = _run_paths(stock(10_000), R(0.0, H=3), years_to_retirement=0, monthly_contribution=0,
                   spending_before_tax=4_000, inflation=0.0, rebalance=False)
    assert t[0].tolist() == pytest.approx([10_000, 6_000, 2_000, 0])

def test_rebalance_snaps_back_to_todays_mix():
    start = vec(Stock=50_000, Bond=50_000); r = R(1.0, H=2)              # Stock doubles, Bond flat
    on = _run_paths(start, r, years_to_retirement=2, monthly_contribution=0, spending_before_tax=0,
                    inflation=0.0, rebalance=True)
    off = _run_paths(start, r, years_to_retirement=2, monthly_contribution=0, spending_before_tax=0,
                     inflation=0.0, rebalance=False)
    assert on[0, -1] == pytest.approx(225_000) and off[0, -1] == pytest.approx(250_000)

def test_gross_spending():
    assert _gross_spending(48_000, "after_tax", 0.15) == pytest.approx(56_470.588, rel=1e-6)
    assert _gross_spending(48_000, "before_tax", 0.15) == 48_000
```

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_wealth.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement** vectorised over paths (numpy), one loop over years.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `feat: yearly contribution-then-spending model`.

### Task 3: `project()` and `POST /wealth/projection`

**Files:** Modify `src/services/wealth.py`, `src/services/schemas/wealth.py`, `src/api/routers/wealth.py`,
`src/api/rate_limit.py` (add `"/wealth/projection"`), `src/api/CLAUDE.md`; Test both test files.

**Interfaces:**
- Consumes: Task 2's `_run_paths`, `_gross_spending`; `dashboard.get_snapshot`; `db.get_all_assets()`.
- Produces:
  - `WealthPeriod(start_year: int, end_year: int, returns_pct: dict[str, float])`
  - `WealthProjectionRequest(method: Literal["monte_carlo", "deterministic"], years_to_retirement: int,
    retirement_years: int, monthly_contribution: float = 0, spending: float, spending_basis:
    Literal["after_tax", "before_tax"] = "after_tax", tax_rate_pct: float = 15, inflation_pct: float = 3,
    rebalance: bool = True, num_simulations: Literal[100, 500, 1000, 2000, 5000, 10000] = 2000, seed: int = 42,
    returns_pct: dict[str, float] | None, vols_pct: dict[str, float] | None,
    correlations: dict[str, dict[str, float]] | None, periods: list[WealthPeriod] | None)` — limits from Global
    Constraints as pydantic bounds; Monte Carlo needs `returns_pct`, `vols_pct`, `correlations`; deterministic needs
    `periods`. Missing type keys → 400 naming them.
  - `LeftOut(ticker: str, account: str, reason: str)`; `Bands(p10, p25, p50, p75, p90: list[float])`;
    `Milestone(year_index: int, calendar_year: int, p10, p25, p50, p75, p90: float)`;
    `SpendingLevel(fraction: float, spending: float, spending_before_tax: float, survival: float, median_end: float,
    p10_end: float, median_runs_out_year_index: float | None)`.
  - `WealthProjection(years: list[int], calendar_years: list[int], retirement_index: int, start_by_type:
    dict[str, float], left_out: list[LeftOut], spending: float, spending_before_tax: float,
    spending_after_tax: float, bands: Bands, survival: float, runs_out_year_index: float | None,
    runs_out_calendar_year: int | None, value_at_retirement: float, first_year_withdrawal: float,
    first_year_rate: float, milestones: list[Milestone], comparison: list[SpendingLevel],
    correlations_adjusted: bool)`. Deterministic: all five bands are the single path; `comparison` is `[]`.
  - `project(data_dir: str, req: WealthProjectionRequest, portfolio: str | None = None, group: str | None = None)
    -> WealthProjection`; `POST /wealth/projection?portfolio=&group=`.
- Definitions (spec "Outcomes"): survival = share of paths with final total > 1e-6; runs-out = first retirement year
  (1-based, counted from retirement start) a path is ≤ 1e-6, median over failing paths; value at retirement =
  median total at index N; `first_year_withdrawal = G × (1+i)^N`; `first_year_rate = first_year_withdrawal /
  value_at_retirement`; milestones at year indices 5, 10, 15, 20, 30, 40, 50 ≤ H plus N (sorted, unique);
  comparison fractions 0.8, 0.9, 1.0, 1.1, 1.2 on the same draws. Calendar year = current year + index.
- Monte Carlo draws: `np.random.default_rng(seed).multivariate_normal(μ, cov, size=(n, H))` with the spec's
  symmetrise / diagonal 1 / clip / eigenvalue-floor clean-up (`correlations_adjusted` true when the floor applied).
- Scope: `get_snapshot(data_dir, portfolio=, group=)`; type from `get_all_assets()`; types outside the six →
  `LeftOut(reason="type X is not modelled")`; snapshot `unpriced` → `LeftOut(reason="no price")`. Nothing left →
  `ValueError("No holdings with a price and a modelled type in this scope.")`.

- [ ] **Step 1: Failing tests**

```python
def test_demo_cds_count_as_cd():
    p = wealth.project("data_demo", mc_request(spending=0), portfolio="Demo Cash & CDs")
    assert p.start_by_type["CD"] == pytest.approx(80_000)

def test_same_seed_same_answer_and_more_spending_survives_less():
    a = wealth.project("data_demo", mc_request(spending=20_000))
    assert a == wealth.project("data_demo", mc_request(spending=20_000))
    surv = [lvl.survival for lvl in a.comparison]
    assert surv == sorted(surv, reverse=True) and [l.fraction for l in a.comparison] == [0.8, 0.9, 1.0, 1.1, 1.2]

def test_zero_volatility_monte_carlo_matches_deterministic():
    mc = wealth.project("data_demo", mc_request(spending=10_000, vols=0))
    det = wealth.project("data_demo", det_request(spending=10_000))      # one period = same returns
    assert mc.bands.p50 == pytest.approx(det.bands.p50)

def test_first_year_rate_uses_the_inflated_withdrawal():
    p = wealth.project("data_demo", det_request(spending=10_000, basis="before_tax", n=15, inflation_pct=3))
    assert p.first_year_withdrawal == pytest.approx(10_000 * 1.03 ** 15)
    assert p.first_year_rate == pytest.approx(p.first_year_withdrawal / p.value_at_retirement)

def test_spending_beyond_the_portfolio_runs_out_cleanly():           # review focus 1
    p = wealth.project("data_demo", det_request(spending=10_000_000, basis="before_tax", n=0, m=5))
    assert p.survival == 0 and p.runs_out_year_index == 1
    assert min(p.bands.p50) >= 0 and all(math.isfinite(v) for v in p.bands.p50)

def test_retire_now_has_no_contributions():                         # review focus 2
    with_c = wealth.project("data_demo", det_request(spending=1_000, basis="before_tax", n=0, monthly=5_000))
    without = wealth.project("data_demo", det_request(spending=1_000, basis="before_tax", n=0, monthly=0))
    assert with_c.bands.p50 == pytest.approx(without.bands.p50)
    assert with_c.value_at_retirement == pytest.approx(sum(with_c.start_by_type.values()))
    assert with_c.first_year_withdrawal == pytest.approx(1_000)

def test_non_psd_matrix_is_adjusted():                              # review focus 3
    p = wealth.project("data_demo", mc_request(spending=0, corr_overrides={("Stock", "ETF"): 1, ("ETF", "Bond"): 1,
                                                                          ("Stock", "Bond"): -1}))
    assert p.correlations_adjusted

def test_gapped_periods_are_refused():                              # review focus 5
    with pytest.raises(ValueError, match="years 6–10"):
        wealth.project("data_demo", det_request(periods=[(1, 5), (11, 45)]))

# api
def test_projection_scope_and_errors(client):
    ok = client.post("/wealth/projection?portfolio=Demo%20Brokerage", json=MC_BODY, headers=DEMO)
    assert ok.status_code == 200
    assert client.post("/wealth/projection?portfolio=x&group=y", json=MC_BODY, headers=DEMO).status_code == 400
    assert client.post("/wealth/projection?portfolio=Nope", json=MC_BODY, headers=DEMO).status_code == 404
    assert client.post("/wealth/projection", json={**MC_BODY, "num_simulations": 7}, headers=DEMO).status_code == 422

def test_projection_is_rate_limited():
    assert rl._is_limited("/wealth/projection")
```

(`mc_request` / `det_request` are test helpers building a request from the default preset; `n` = years to
retirement, `m` = retirement years, default 15 and 30. Review focus 4 — all holdings unpriced — is covered by a
`tmp_path` dataset with one asset and no price file: expect the `ValueError` above.)

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_wealth.py tests/api/test_wealth.py -q`
  — Expected: FAIL.
- [ ] **Step 3: Implement** the schemas, `project`, the route (scope query params as on `/risk`), the limiter entry.
- [ ] **Step 4: Run** the Step 2 command plus `tests/api/test_rate_limit.py tests/test_lint_domain_layering.py` —
  Expected: PASS. Time a 10,000-run, 80-year request on `data` and note it in the ledger.
- [ ] **Step 5: Commit** `feat: POST /wealth/projection`.

### Task 4: Retirement screen

**Files:**
- Create: `web/packages/frontend/src/views/Retirement.tsx`, `web/packages/frontend/src/components/BandChart.tsx`
- Modify: `web/packages/frontend/src/api.ts`, `web/packages/frontend/src/App.tsx` (view `'retirement'` after
  `'projection'`, icon, title "Retirement"), `web/CLAUDE.md` (Screens row)

**Interfaces:**
- Consumes: Task 1 and 3 endpoints. `api.ts`: TS mirrors of the schemas; `fetchWealthPresets()`,
  `fetchWealthProjection(body, {dataDir, portfolio, group})`.
- `BandChart({ x: number[], bands: {p10,p25,p50,p75,p90: number[]}, marker?: {index: number, label: string},
  single?: boolean })` — P10–P90 and P25–P75 bands, median line, dashed vertical marker; `single` draws only the
  median line. Colours from tokens (`cssVar`), `useThemeTick`.

- [ ] **Step 1: Implement.**
  - Plan card fields and defaults per the spec. The spending default is computed once from the scope's value
    (`fetchDashboard` total × 0.04 × (1 − 0.15), rounded to $1,000) and resets on scope change. Below it, "withdraws
    $X/yr before tax in today's dollars" (or "leaves $X/yr after tax"), from the response.
  - Headline cards: Survival, At retirement (median), First-year withdrawal rate (with the after-tax share when the
    basis is after tax), Runs out (median).
  - Then the chart (marker "Retirement" at `retirement_index`), the comparison table (Monte Carlo only) and the
    milestones table.
  - Assumptions card. Monte Carlo: preset select, runs select, a μ/σ table per type, a 6×6 correlation grid (editing
    a cell sets its mirror; diagonal read-only). Deterministic: 1–3 periods with an end-year input each; the screen
    keeps them contiguous over 1…N+M and re-splits evenly when N or M changes (review focus 5).
  - Changing the preset refills μ, σ and correlations.
  - "Show in today's dollars" divides displayed values by `(1 + inflation)^index` (display only).
  - Recompute 400 ms after the last edit; ignore stale responses (sequence counter).
  - Notes: left-out holdings by name and reason; "Correlations were adjusted to a valid matrix." when flagged.
  - States: error (start-the-API hint only when `status === 0`), loading skeleton, loaded.
- [ ] **Step 2: Verify** `cd web && npm run build && npm run typecheck && npm run lint` — Expected: exit 0; new
  `set-state-in-effect` warnings of the existing pattern ledgered.
- [ ] **Step 3: Commit** `feat: Retirement screen`.

### Task 5: Browser check and docs

- [ ] **Step 1: Browser check** on a scratch copy of the demo (checksum `data/` and `data_demo/` before and after):
  1. Loads under All with defaults; the four cards and the chart draw; spending default matches the rule.
  2. Raising spending lowers survival.
  3. Switching to before tax changes the before-tax line.
  4. Retire in 0 puts the marker at the start.
  5. Picking "1970s Stagflation" refills Stock μ to 5.9.
  6. Editing a correlation cell mirrors it.
  7. Deterministic with a −10% Stock period over years 16–20 and 7% after: one line, comparison table hidden.
  8. Changing retirement years keeps periods valid (no 400).
  9. "Show in today's dollars" shrinks the final median.
  10. Scope to Demo Cash & CDs: the starting value includes the $80,000 of CDs.
  11. No overflow at 400 px; no page errors.
- [ ] **Step 2: Docs.**
  - Checklist row "Wealth projection" → ported, verified (plan 2g): the Retirement screen, with the behaviour changes
    (retirement date with contributions, fixed spending in today's dollars, flat tax, one pool, no goal; Streamlit
    unchanged).
  - A "Verified in plan 2g" section.
  - A "Known bugs" line: the Dashboard snapshot files CD (and any type outside its five buckets) as Stock.
- [ ] **Step 3: Full suite** `uv run --extra dev python -m pytest -q` — Expected: only the 3 baseline failures.
- [ ] **Step 4: Commit** `docs: mark wealth projection ported as Retirement`.
