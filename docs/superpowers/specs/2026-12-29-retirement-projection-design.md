# Retirement projection — design

Status: approved 2026-12-29. Plan 2 item: "Wealth projection (method, SWR, presets, correlation
editor)", `src/app.py:1390-1979`. Spec `2026-12-27-rayfin-frontend-design.md` item 4 asked for Streamlit's method moved
into a service; the conversation extended the model (below), so this is the port **and** a redesign around the user's
question.

## Intent

The user uses Streamlit's Wealth Projection to answer one question: **can my portfolio support withdrawals in
retirement under various return scenarios across time?** In particular, **sequence-of-returns risk**: bad returns
early in retirement do the most damage, because spending sells into the fall. A long-run average return hides that.

Their plan has two phases: the portfolio **keeps growing, with contributions, until a future retirement date**, then
pays **a fixed yearly spending amount in today's dollars**, grown by inflation. They want to set that amount **before
or after tax**, with an **approximate flat tax rate**.

## Goals

- A new **Retirement** screen in the Rayfin app, next to Projection, that answers the question above for the current
  scope (one portfolio, one group or All).
- Two methods, both from Streamlit:
  - **Monte Carlo:** random annual returns per asset type, correlated through a 6×6 matrix, with historical regime
    presets and editable returns, volatilities and correlations. Gives a survival rate.
  - **Deterministic:** up to 3 periods, each with a fixed return per asset type, so a bad stretch can be placed exactly
    at retirement. Gives one path.
- All maths in a framework-free service (`src/services/wealth.py`); the browser only draws.

## Non-goals

- Taxes beyond one flat rate on withdrawals: no brackets, no account types (Roth, traditional, taxable), no tax on
  growth or dividends before retirement.
- Other income (Social Security, pensions) and one-off expenses.
- A goal amount (Streamlit had one): here success means the money lasts.
- Per-portfolio lines (Streamlit drew one per portfolio): spending is shared across the scope, so the scope is one pool.
- Changing Streamlit: its Wealth Projection stays as it is (it withdraws a % of today's value from year 1). It goes
  away when the port is complete.
- Changing the existing Projection screen (fitted from price history; a different question).

## Anti-goals

- Anything that makes a bad future look safer than it is. That is why spending is a fixed amount, not a % of the
  value at retirement (a bad run before retirement would shrink the withdrawals and hide the risk).
- Silently dropping money from the starting value. Streamlit skipped holdings outside its six types without saying so.

## Approaches

- **New service + endpoint + screen (chosen).** One `POST` takes the settings and returns everything the screen draws.
- Reuse `services.risk.simulate_paths`: rejected. It fits one daily return series from price history; this model is
  annual, per asset type, with a correlation matrix. Forcing one into the other complicates the agents' engine.
- Compute in the browser: rejected. The spec keeps financial maths in the API, and 10,000 runs × 80 years × 6 types is
  too heavy for the page.
- Port Streamlit to the service: rejected (see non-goals).

## The model

Annual steps, nominal dollars. Years `y = 1 … H`, where `H = N + M`: `N` years until retirement (0–50), `M` years of
retirement (1–60). `H` is at most 80.

**Starting values per asset type.** From the scope's holdings (`dashboard.get_snapshot` values), grouped by each
holding's **real type from the security master**. The snapshot files any type outside its five buckets under
"Stock" (the demo's two CDs show as stocks on the Dashboard; a pre-existing bug, not fixed here), so the service must
not use `Holding.asset_type`. Types are the six Streamlit uses: Stock, ETF, Bond, Fund, Cash, CD. Holdings of any
other type, and holdings in the snapshot's `unpriced` list, are **left out and named** in the response. Working at
type level is exact: positions of one type share a return draw, and contributions, withdrawals and rebalancing are all
proportional.

**Target weights** `w_t` = each type's share of the starting total (today's mix).

**Each year y**, per path:
1. Returns: `v_t ← max(0, v_t × (1 + r_t,y))`, with `r` clipped at −0.99.
2. If `y ≤ N`: add the year's contribution `12 × monthly`, split by `w_t`. Contributions are flat nominal (not
   inflation-adjusted), matching the Projection screen.
3. If `y > N`: withdraw `W_y = G × (1 + inflation)^(y − 1)`, where `G` is the before-tax amount in today's dollars
   (below). Inflation runs from today because the amount is in today's dollars. Take `min(W_y, total)` pro rata.
4. If rebalancing is on: `v_t ← total × w_t`.

**Tax.** The user enters an amount `A`, a basis (after tax or before tax) and a rate `T` (0–60%).
- After tax: `G = A / (1 − T)`.
- Before tax: `G = A`; the screen shows `A × (1 − T)` as what's left to spend.

The portfolio always pays `G`.

**Outcomes.**
- **Survival:** the share of paths whose total is above $0.000001 at year `H`. Once a path reaches 0 in retirement it
  stays at 0.
- **Runs out:** the first retirement year a path hits 0, reported as a calendar year and as "years into retirement".
  Monte Carlo gives the median over the paths that run out; "—" if none do.
- **Value at retirement:** the total after year `N`. Year 0 when `N = 0`.
- **First-year withdrawal rate:** the first retirement year's actual before-tax withdrawal `W_{N+1}` (nominal, so
  grown by inflation from today) ÷ the median value at retirement (nominal). This is the number to hold against the
  4% rule. Dividing today's-dollar `A` by a nominal value `N` years out would understate it by about a third with the
  defaults (≈4% shown for ≈6% real), which the anti-goals rule out. The "Show in today's dollars" toggle does not change
  it (it is a ratio). The after-tax share is shown beside it when the basis is after tax.

**Monte Carlo.**
- Draws: one multivariate normal per (path, year) over the six types, with mean `μ`, covariance `corr × σσᵀ`.
- Correlation clean-up: the matrix is symmetrised `(C + Cᵀ)/2`, the diagonal set to 1, and values clipped to [−1, 1].
  If the covariance is not positive semi-definite, negative eigenvalues are floored at 1e-10, as in Streamlit, and the
  response says the matrix was adjusted.
- Runs: 100, 500, 1,000, 2,000, 5,000 or 10,000. Fixed seed 42 by default, so an edit moves the result only because of
  the edit; the request may pass another seed (tests).
- Percentiles: P10, P25, P50, P75, P90 per year.

**Deterministic.** Up to 3 periods covering years 1…H with no gaps or overlaps. Each period has a return per type.
One path; survival is yes or no, plus the run-out year.

**Spending comparison.** The same return paths at 80%, 90%, 100%, 110% and 120% of `A` (same basis). For each level:
survival, median and P10 value at the end, and median run-out year. Monte Carlo only.

**Milestones.** Values (Monte Carlo: P10–P90) at years 5, 10, 15, 20, 30, 40 and 50 within `H`, plus the retirement
year.

## API

- **`GET /wealth/presets`.** The forward-looking default first, then `WEALTH_MC_PRESETS` (1970s Stagflation … 2020s
  Rate-Hike Era). Each carries returns, volatilities and the full correlation matrix, in percent and decimals as today.
  - The default's numbers move from `app.py` into `src/scenarios.py` as constants: returns Stock 8, ETF 7, Bond 3.5,
    Fund 6, Cash 4.5, CD 4.5; vols 18, 14, 5, 11, 0.5, 0; `DEFAULT_ASSET_CORRELATIONS`. `app.py` keeps its own copy.
  - `/scenarios/regimes` stays as it is.
- **`POST /wealth/projection?portfolio=&group=`.** Scope as on the other screen endpoints (both is a 400; unknown is a
  404; no usable holdings is a 400).
  - Body: method, years to retirement, retirement years, monthly contribution, amount, basis, tax rate, inflation,
    rebalance, plus either the Monte Carlo settings (runs, seed, μ and σ per type, correlation matrix) or the periods.
  - Response: years and calendar years, the retirement year, starting values by type, left-out holdings, the
    before-tax amount, the path or the percentile bands, the outcomes, milestones, the comparison table, and the
    matrix-adjusted flag.
- Added to the rate limiter (10,000 runs is as heavy as `/risk`). The `/wealth` prefix goes into `vite.config.ts`.

## Screen

```
Retirement                                   Scope: All · Live dataset
┌ Plan ───────────────────────────────────────────────────────────────────┐
│ Retire in [15] yrs   Contribute [$0]/mo until then   Retirement [30] yrs │
│ Spend [$48,000]/yr  (•) after tax ( ) before tax   Tax rate [15]% approx │
│   → withdraws $56,471/yr before tax in today's dollars                   │
│ Inflation [3.0]%   ☑ Rebalance yearly   Method (•) Monte Carlo ( ) Det.  │
└──────────────────────────────────────────────────────────────────────────┘
 Survival · At retirement (median) · First-year withdrawal rate · Runs out (median)
┌ Range of outcomes (P10–P90, P25–P75, median) ─── retirement ┆ ──────────┐
┌ Survival at other spending levels ┐ ┌ Percentiles at milestones ┐
┌ Assumptions: preset, runs, μ/σ per type, 6×6 correlations (mirrored, diagonal 1) │
│   Deterministic: up to 3 periods × return per type                              │
Note: left-out holdings by name; "correlations adjusted" when it happened.
```

**Defaults.**
- Plan: retire in 15 years, $0 a month, 30-year retirement, 3% inflation, rebalance on, Monte Carlo.
- Spending: after tax at 15%, with the amount set so the before-tax withdrawal is 4% of the scope's current value,
  rounded to $1,000.
- Monte Carlo: 2,000 runs, forward-looking preset. Deterministic: one period with the default returns.

**Behaviour.**
- Changing the preset re-fills μ, σ and the correlations; edits stand until the preset changes, as in Streamlit.
- Editing a correlation cell mirrors it.
- **"Show in today's dollars"** (my call, off by default): divides every value by `(1 + inflation)^y`, which makes 45
  years readable.
- Follows the current scope. Usual three states (error, loading, loaded); uncertainty shown inline.

## Left to the builder

Exact request and response field names; form layout and validation copy; whether settings recompute on each change
(debounced) or on a Run button; how the chart marks the retirement year; table styling.

## Calls I made (for the user to check)

- Holdings outside the six types and unpriced holdings are left out and named (Streamlit valued unpriced ones at
  cost and dropped other types silently).
- Contributions are flat nominal, added at the end of each year, split by today's mix.
- Inflation on spending runs from today, not from the retirement date.
- "Show in today's dollars" toggle.
- The default spending amount is derived from the scope's value.
- The headline rate is the first retirement year's real withdrawal ÷ the median value at retirement, both nominal
  (raised by the builder check). The Plan box shows the before-tax amount in today's dollars, not a percentage, so
  no second, differently-based rate sits next to it.
- Holdings of types outside the six: none exist in the live or demo data today, so in practice the "left out" note
  names unpriced holdings.
