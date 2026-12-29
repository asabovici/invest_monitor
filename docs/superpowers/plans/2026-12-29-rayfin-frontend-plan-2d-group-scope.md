# Rayfin Front End, Plan 2d: group scope

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A portfolio group becomes a third kind of scope (next to All and one portfolio) in the API and the Rayfin app.

**Architecture:** `dashboard.get_snapshot` is the single place that narrows holdings; it learns a `group` argument and keeps rows whose portfolio is a member. Exposure, risk, income and performance already build on the snapshot, so they only pass `group` through. The app's route carries `portfolio=` or `group=` in the hash, the rail lists groups, and the seven aggregate screens pass the group to the API.

**Tech Stack:** Python 3 / FastAPI / pydantic / pandas, pytest; React + TypeScript (Rayfin scaffold, Vite), oxlint; Playwright for the browser check.

**Spec:** `docs/superpowers/specs/2026-12-29-group-scope-design.md`

## Global Constraints

- Branch `feature/group-scope` (exists, spec committed). Tests first, commit after each task, commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Baseline: `uv run --extra dev python -m pytest -q` had 3 known failures in `tests/test_database.py` in earlier plans. Record the actual baseline before Task 1; no new failures allowed.
- Service-layer errors are `ValueError`s phrased for `src/api/errors.py`: "not found" → 404, anything else → 400. Routers do not catch.
- No financial logic in TypeScript; group membership is resolved only on the server.
- Group names match exactly (they are already unique ignoring case).
- **Deviation from spec item 5 (my call):** instead of every router turning a scope into a list, `get_snapshot` resolves the group in one place and the other services pass `group` through. Same behaviour, one resolution point.

## Review Focus

1. **`portfolio` and `group` both given** → 400 "not both", on every screen route, not silently one of them. Tested in Task 2.
2. **Group with no members / only empty portfolios** → `/dashboard` 200 with zero totals; the other routes 400 "No priced holdings…" exactly as for an empty portfolio. Tested in Tasks 1 and 2.
3. **A group whose member was deleted after the page loaded** → the deleted portfolio is gone from the membership (delete already removes it), so the group's numbers shrink rather than error. Tested in Task 1.
4. **Income under a group** must project only members' accounts, not every portfolio (today it loops over `db.list_portfolios()` when unscoped). Tested in Task 1.
5. **Hash with both `portfolio=` and `group=`** (hand-edited link) → treated as the portfolio scope, and the next navigation writes only one. Checked in Task 4's browser run.

---

### Task 1: Services accept a group

**Files:**
- Modify: `src/services/groups.py` (add `group_members`)
- Modify: `src/services/dashboard.py:71-90` (`get_snapshot`)
- Modify: `src/services/exposure.py:129-141`, `src/services/risk.py:306-330`, `src/services/income.py:49-75`, `src/services/performance.py:37-50`
- Test: `tests/services/test_dashboard.py`, `tests/services/test_income.py`

**Interfaces:**
- Produces: `groups.group_members(data_dir: str, name: str) -> list[str]` — raises `ValueError(f"Group {name!r} not found.")` for an unknown name.
- Produces: keyword `group: str | None = None` on `dashboard.get_snapshot`, `exposure.get_exposure`, `risk.get_risk` (last parameter), `income.get_income`, `performance.get_performance`. Passing both `portfolio` and `group` raises `ValueError("Give a portfolio or a group, not both.")`.

- [ ] **Step 1: Write the failing tests** in a new `class TestGroupScoping` in `tests/services/test_dashboard.py`, using the existing `data_dir` fixture (a `tmp_path` copy of `data_demo`, which has no groups) and creating groups with `src.services.groups.create_group` / `set_group_members`:

```python
def test_group_snapshot_holds_only_members(self, data_dir):
    _group(data_dir, "Taxable", ["Demo Brokerage", "Demo Cash & CDs"])
    snap = dashboard.get_snapshot(data_dir, group="Taxable")
    assert {h.account for h in snap.holdings} == {"Demo Brokerage", "Demo Cash & CDs"}

def test_group_equals_sum_of_its_members(self, data_dir):
    _group(data_dir, "Taxable", ["Demo Brokerage", "Demo Cash & CDs"])
    g = dashboard.get_snapshot(data_dir, group="Taxable")
    parts = [dashboard.get_snapshot(data_dir, portfolio=p) for p in ("Demo Brokerage", "Demo Cash & CDs")]
    assert g.market_value == pytest.approx(sum(p.market_value for p in parts), abs=0.01)
    assert g.series.dates == dashboard.get_snapshot(data_dir).series.dates

def test_empty_group_is_an_empty_snapshot(self, data_dir):
    _group(data_dir, "Empty", [])
    snap = dashboard.get_snapshot(data_dir, group="Empty")
    assert snap.holdings == [] and snap.market_value == 0

def test_deleted_member_drops_out(self, data_dir):
    _group(data_dir, "Taxable", ["Demo Brokerage", "Demo Cash & CDs"])
    portfolios.delete_portfolio(data_dir, "Demo Cash & CDs")
    snap = dashboard.get_snapshot(data_dir, group="Taxable")
    assert {h.account for h in snap.holdings} == {"Demo Brokerage"}

def test_unknown_group_is_not_found(self, data_dir):
    with pytest.raises(ValueError, match="Group 'Nope' not found"):
        dashboard.get_snapshot(data_dir, group="Nope")

def test_portfolio_and_group_together_is_refused(self, data_dir):
    _group(data_dir, "Taxable", ["Demo Brokerage"])
    with pytest.raises(ValueError, match="not both"):
        dashboard.get_snapshot(data_dir, portfolio="Demo Brokerage", group="Taxable")
```

`_group(data_dir, name, members)` is a module-level helper: `create_group` then `set_group_members`. In `tests/services/test_income.py` add (with the same kind of `tmp_path` copy fixture if the file lacks one):

```python
def test_group_income_covers_only_members(data_dir):
    _group(data_dir, "Retire", ["Demo Retirement"])
    g = income.get_income(data_dir, group="Retire")
    one = income.get_income(data_dir, portfolio="Demo Retirement")
    assert g.annual_income == pytest.approx(one.annual_income, abs=0.01)
    assert {r.account for r in g.holdings} <= {"Demo Retirement"}
```

(Use the real field names of `IncomeReport`; check `src/services/schemas/` before writing.)

- [ ] **Step 2: Run them and see them fail**

Run: `uv run --extra dev python -m pytest tests/services/test_dashboard.py tests/services/test_income.py -q`
Expected: FAIL with `TypeError: get_snapshot() got an unexpected keyword argument 'group'`.

- [ ] **Step 3: Implement.** `group_members` reads `db.list_groups()` / `db.get_group_members()`. In `get_snapshot`, refuse both, then filter `positions` with `positions["portfolio_name"].isin(members)` for a group; the portfolio branch stays as is. The four other services add the keyword and pass it to `get_snapshot`. In `get_income`, replace `accounts = [portfolio] if portfolio is not None else db.list_portfolios()` with the sorted set of `h.account for h in snap.holdings`, which is right for all three scopes.

- [ ] **Step 4: Run the service suites**

Run: `uv run --extra dev python -m pytest tests/services -q`
Expected: PASS (existing scoping tests unchanged, including `test_absent_scope_is_unchanged`).

- [ ] **Step 5: Commit** — `feat: services take a group scope`

### Task 2: `group=` on the five screen routes

**Files:**
- Modify: `src/api/routers/dashboard.py`, `exposure.py`, `risk.py`, `income.py`, `performance.py`
- Test: `tests/api/test_screens.py`

**Interfaces:**
- Consumes: the `group` keyword from Task 1.
- Produces: `GET /dashboard|/exposure|/risk|/income|/performance?group=<name>`, query description "Scope to one portfolio group; omit for all. Not with `portfolio`."

- [ ] **Step 1: Write the failing tests.** Add `/performance` to a new `GROUP_SCREENS = SCREENS + ["/performance"]` list. Add a fixture `group_dir(tmp_path)` that copies `data_demo` to `tmp_path`, calls `reset_db_cache()`, and creates group `Taxable` = `["Demo Brokerage", "Demo Cash & CDs"]` and group `Empty` = `[]` through the service; requests send `{"X-Data-Dir": group_dir}`. Parametrized over `GROUP_SCREENS`:
  - `test_group_scope_is_smaller_than_the_whole`: 200, and for routes whose body has `market_value`, `0 < group < whole`. (For `/performance` assert 200 and that the set of tickers in the body ⊆ the members' tickers.)
  - `test_unknown_group_is_404`: `"not found"` in `detail`.
  - `test_portfolio_and_group_is_400`: `"not both"` in `detail`.
  - `test_empty_group`: `/dashboard` 200 with `market_value == 0`; every other route 400.

- [ ] **Step 2: Run and see them fail**

Run: `uv run --extra dev python -m pytest tests/api/test_screens.py -q`
Expected: FAIL — the unknown `group` param is ignored, so the 404/400 assertions fail.

- [ ] **Step 3: Implement.** Each router gets `group: Annotated[str | None, Query(description=...)] = None` and passes `group=group` to its service. No try/except.

- [ ] **Step 4: Run** `uv run --extra dev python -m pytest tests/api -q` — PASS.

- [ ] **Step 5: Commit** — `feat: screen routes take ?group=`

### Task 3: Groups in the app's scope

**Files:**
- Modify: `web/packages/frontend/src/api.ts` (`fetchDashboard`, `fetchExposure`, `fetchIncome`, `fetchPerformance`, `fetchRisk`)
- Modify: `web/packages/frontend/src/App.tsx` (route, hash, rail, chip, resets)
- Modify: `web/packages/frontend/src/views/{Dashboard,Holdings,Exposure,Risk,Projection,Income,Performance}.tsx`, `views/Groups.tsx`, `components/NeedsPortfolio.tsx`

**Interfaces:**
- Consumes: `?group=` from Task 2; `fetchGroups()` (exists, returns `GroupInfo[]` with `members`).
- Produces: `Route = { view: View; portfolio: string | null; group: string | null }` — at most one non-null. Screen props become `{ dataDir, portfolio, group }`. Fetchers take `group?: string | null` after `portfolio` (in `fetchRisk`, a `group` field in its params object). `Groups` gets `onChanged: (deleted?: string) => void`.

- [ ] **Step 1: Routing.** `routeFromHash` reads `group`; if both are present, keep `portfolio` and drop `group`. `hashFor` writes `portfolio=` or `group=`, never both. Every `go(...)` that sets one clears the other. Nav buttons keep the current scope.
- [ ] **Step 2: Rail.** Fetch `fetchGroups(dataDir)` alongside portfolios (same `railTick` effect). Show a "Groups" label and one button per group that has at least one member in the non-empty `names` list, below the portfolio buttons, using a distinct icon. The scope chip reads `Group: <name> (<n>)` where `n` is the member count from `GroupInfo`, else the portfolio name, else "All portfolios".
- [ ] **Step 3: Resets.** `switchDataset` resets either scope to All. `Groups` calls `onChanged()` after create, save and delete, and `onChanged(name)` after delete; App's handler bumps `railTick` and, if `name` is the current group (read with `routeFromHash()`, as `portfoliosChanged` does), goes to All.
- [ ] **Step 4: Screens.** The seven aggregate views pass `group` to their fetcher and add it to their effect deps. Dashboard's "By account" card and Holdings' account column/grouping show when `!portfolio` (true for All and for a group), as today. Per-portfolio screens need no change: `portfolio` is null under a group, so they already show `NeedsPortfolio`; change its line to "…is calculated per portfolio, so there’s no all-accounts or group view."
- [ ] **Step 5: Check** — `cd web && npm run build && npm run typecheck && npm run lint`, all clean.
- [ ] **Step 6: Commit** — `feat: groups as a scope in the Rayfin app`

### Task 4: Browser check and docs

**Files:**
- Modify: `docs/superpowers/parity/checklist.md`, `src/api/CLAUDE.md` (screen-endpoint scoping paragraph), `src/services/CLAUDE.md` (aggregate screen endpoints), `web/CLAUDE.md`

- [ ] **Step 1: Browser run.** Playwright in headless Chromium against a **scratch copy of `data_demo`**, API started from a temp working directory, as in plan 2c. Checksum `data/` and `data_demo/` (name, size, mtime) before and after; they must not change. Check:
  - Create group `Taxable & Co 100% #1?` with Demo Brokerage and Demo Cash & CDs on the Groups screen; it appears in the rail without a reload. An empty group does not.
  - Under the group: Dashboard total equals the sum of the two portfolios' totals; Holdings shows only their rows; Exposure, Risk, Projection, Income and Performance load with no error card; the chip reads `Group: Taxable & Co 100% #1? (2)`.
  - Attribution, Correlation, Stress, Trades and Positions show "Pick a portfolio".
  - Deep link `#risk?group=Taxable%20%26%20Co%20100%25%20%231%3F` opens scoped; `#risk?portfolio=Demo%20Brokerage&group=...` opens as the portfolio.
  - Switching to Live resets to All. Deleting the scoped group on the Groups screen resets to All and removes it from the rail.
  - No horizontal overflow at 400 px; no page errors.
- [ ] **Step 2: Docs.** Checklist row "Group filter and combined view" → `ported, verified (plan 2d)`, noting the combined toggle is gone (a group scope is the combined view) and Attribution/Correlation/Stress don't take a group yet; add a "Verified in plan 2d" section listing the checks. Mark the VaR "needs your decision" section as decided (service method is the reference). Update the CLAUDE.md files' scoping text to `?portfolio=` **or** `?group=`.
- [ ] **Step 3: Full suite** — `uv run --extra dev python -m pytest -q`: no failures beyond the baseline.
- [ ] **Step 4: Commit** — `docs: mark group scope ported`

Stop only the processes started here. Nothing is pushed and no PR is opened unless asked.
