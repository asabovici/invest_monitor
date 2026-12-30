# Demo Reset Implementation Plan (plan 2f)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reset (or first set up) the demo dataset from the Rayfin app, ending with every screen working.

**Architecture:** `src/demo.py`'s `seed()` also calculates daily metrics and `reset()` keeps the sector betas, so
Streamlit, the CLI and the app all get a working demo. A framework-free `services/demo.reset_demo()` guards the
folder, and `POST /demo/reset` always targets `data_demo/`. The rail gets one button with a confirmation.

**Tech Stack:** Python 3.12, pandas, FastAPI, pydantic; React 19 + TypeScript (Vite via rayfin-local).

**Spec:** `docs/superpowers/specs/2026-12-29-demo-reset-design.md`

## Global Constraints

- Reset acts only on `data_demo/`; the endpoint never reads `X-Data-Dir`.
- `sector_betas.parquet` survives a reset; everything else in the folder is deleted.
- Switching to Demo writes nothing; only the button writes.
- Service layer: no `fastapi`/`click`/`streamlit` imports; `ValueError` phrasing per `src/services/CLAUDE.md`.
- Every router prefix is listed in `web/packages/frontend/vite.config.ts` (`tests/test_frontend_proxy.py`).
- Tests never touch the real `data/` or `data_demo/`: use `tmp_path` (and `monkeypatch.chdir` for the endpoint).
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Reset while the demo folder does not exist at all → it is created and seeded, not an error.
2. A path that only *looks* like the demo (`data_demo/../data`, `data_demo/`, `/abs/x/data_demo`) — the guard
   compares the normalised folder name; `data_demo/../data` must be refused.
3. After a reset the API serves the new data, not a cached `Database` view of the deleted folder.
4. A reset failure (API down, 500) leaves the rail usable and says what happened; the confirmation can be cancelled.
5. A demo whose portfolios all have no positions: the button still offers Reset with confirmation (it decides
   "Set up" from the total portfolio count, empty ones included).

---

### Task 1: Seed calculates metrics; reset keeps sector betas

**Files:**
- Modify: `src/demo.py` (`reset`, `seed`), `src/cli.py:136-141` (`demo reset` help and message)
- Test: `tests/services/test_demo.py` (new)

**Interfaces:**
- Produces: `demo.reset(data_dir: str = DEMO_DATA_DIR) -> None`, `demo.seed(data_dir, with_prices=True) -> Database`
  (unchanged signatures), `demo.KEPT_ON_RESET: tuple[str, ...] = ("sector_betas.parquet",)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_seed_calculates_metrics(tmp_path):
    db = demo.seed(str(tmp_path / "data_demo"))
    m = db.get_daily_portfolio_metrics()
    assert set(m["portfolio_name"]) == set(demo.DEMO_PORTFOLIOS)

def test_reset_keeps_sector_betas_only(tmp_path):
    d = tmp_path / "data_demo"; demo.seed(str(d))
    (d / "sector_betas.parquet").write_bytes(b"x")   # stand-in; only presence matters
    demo.reset(str(d))
    assert sorted(p.name for p in d.iterdir()) == ["sector_betas.parquet"]

def test_reset_missing_folder_is_fine(tmp_path):
    demo.reset(str(tmp_path / "data_demo"))           # no error
```

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_demo.py -q` — Expected: FAIL
  (no metrics; reset removes the folder).
- [ ] **Step 3: Implement.** `seed()`: when `with_prices`, call `AttributionEngine(db).refresh_all()` after the fund
  profiles. `reset()`: delete every entry in the folder whose name is not in `KEPT_ON_RESET` (files and the `prices/`
  directory); do nothing if the folder is missing. CLI `demo reset`: help "Delete data_demo/ except the stored sector
  betas." and matching message.
- [ ] **Step 4: Run** the same command — Expected: PASS.
- [ ] **Step 5: Commit** `feat: demo seed calculates metrics and reset keeps sector betas`.

### Task 2: `reset_demo` service and `POST /demo/reset`

**Files:**
- Create: `src/services/demo.py`, `src/services/schemas/demo.py`, `src/api/routers/demo.py`
- Modify: `src/api/main.py` (import list and `include_router`),
  `web/packages/frontend/vite.config.ts` (add `'/demo'`), `src/api/CLAUDE.md`, `src/services/CLAUDE.md` (layout)
- Test: `tests/services/test_demo.py`, `tests/api/test_demo.py` (new)

**Interfaces:**
- Consumes: Task 1's `demo.reset`, `demo.seed`, `demo.KEPT_ON_RESET`.
- Produces: `reset_demo(data_dir: str = "data_demo") -> DemoResetResult`;
  `DemoResetResult(portfolios: list[str], metric_days: int, kept: list[str])` — `portfolios` sorted, `metric_days`
  the number of distinct dates in `daily_portfolio_metrics`, `kept` the `KEPT_ON_RESET` files that exist.
  `POST /demo/reset` → 200 `DemoResetResult`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/services/test_demo.py
def test_reset_demo_gives_every_screen_data(tmp_path):
    d = str(tmp_path / "data_demo")
    r = reset_demo(d)
    assert r.portfolios == sorted(demo.DEMO_PORTFOLIOS) and r.metric_days > 200
    assert get_snapshot(d).holdings
    assert get_performance(d).dates
    assert attribution(d, "Demo Brokerage").dates
    get_risk(d); get_income(d)                        # no error

def test_reset_demo_drops_added_data(tmp_path):
    d = str(tmp_path / "data_demo"); reset_demo(d)
    groups.create_group(d, "Mine", "")
    reset_demo(d)
    assert groups.list_groups(d) == []

@pytest.mark.parametrize("bad", ["data", "data_demo/../data", "elsewhere"])
def test_reset_demo_refuses_other_folders(tmp_path, bad):
    with pytest.raises(ValueError, match="Only the demo dataset"):
        reset_demo(str(tmp_path / bad))

def test_reset_demo_serves_new_data_after_cached_read(tmp_path):
    d = str(tmp_path / "data_demo"); reset_demo(d)
    groups.create_group(d, "Mine", "")
    assert groups.list_groups(d)                      # warms _get_db for d
    reset_demo(d)
    assert groups.list_groups(d) == []

# tests/api/test_demo.py
def test_reset_ignores_data_dir_header(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir(); (tmp_path / "data" / "keep.txt").write_text("live")
    r = TestClient(app).post("/demo/reset", headers={"X-Data-Dir": "data"})
    assert r.status_code == 200 and "Demo Brokerage" in r.json()["portfolios"]
    assert (tmp_path / "data" / "keep.txt").read_text() == "live"
    assert (tmp_path / "data_demo" / "portfolios.parquet").exists()
```

(Use the existing service names: `dashboard.get_snapshot`, `performance.get_performance`, `reports.attribution`,
`risk.get_risk`, `income.get_income`, `groups.create_group(data_dir, name, description="")`,
`groups.list_groups(data_dir)`.)

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_demo.py tests/api/test_demo.py -q` —
  Expected: FAIL (import error).
- [ ] **Step 3: Implement.** Guard: `os.path.basename(os.path.normpath(data_dir)) != "data_demo"` →
  `ValueError("Only the demo dataset (data_demo) can be reset.")` (400). Then `demo.reset`, `demo.seed`,
  `reset_db_cache()`, build the result through `_get_db`. Router: `APIRouter(prefix="/demo", tags=["demo"])`,
  `POST /reset` with no `data_dir_dep`; docstring says it always acts on `data_demo/` and is synchronous (under a
  second on the demo). Add `/demo` to the proxy list; document both in the CLAUDE.md tables (long-running list: not
  needed).
- [ ] **Step 4: Run** the Step 2 command plus `tests/test_frontend_proxy.py` — Expected: PASS.
- [ ] **Step 5: Commit** `feat: POST /demo/reset rebuilds the demo dataset`.

### Task 3: Rail button

**Files:**
- Modify: `web/packages/frontend/src/api.ts`, `web/packages/frontend/src/App.tsx`, `web/CLAUDE.md`
  (styles in the existing stylesheet if needed)

**Interfaces:**
- Consumes: `POST /demo/reset` → `DemoResetResult`.
- Produces: `api.ts` `DemoResetResult` type and `resetDemo(): Promise<DemoResetResult>` (no data dir argument; no
  `X-Data-Dir` header sent).

- [ ] **Step 1: Implement.**
  - `App.tsx`: keep the total portfolio count from `fetchPortfolios` (empty ones included) alongside `names`.
  - Under the Dataset buttons, only when `dataDir === 'data_demo'`: a button "Reset demo data", or
    "Set up demo data" when the count is 0. Reset opens an inline confirmation in the rail: "Deletes the demo
    portfolios, anything you added to them (portfolios, trades, groups) and the production run history, then
    rebuilds the sample portfolios. Sector betas are kept." with **Reset** and **Cancel**. Set up skips it.
  - While running: button disabled, label "Resetting…". On success: scope to All, bump `railTick`, and remount the
    screens by adding a reset counter to a `key` on the main view container. On failure: inline error in the rail
    (`ApiError.message`; the start-the-API hint only when `status === 0`), confirmation closed, button usable.
- [ ] **Step 2: Verify** `cd web && npm run build && npm run typecheck && npm run lint` — Expected: exit 0; lint
  warnings no more than the current 15 plus any `set-state-in-effect` of the existing pattern (ledger a ruling).
- [ ] **Step 3: Docs.** `web/CLAUDE.md` Scope/Dataset note: the demo button, what it deletes, that switching never
  writes.
- [ ] **Step 4: Commit** `feat: reset or set up the demo from the rail`.

### Task 4: Browser check, suite check against a reset demo, docs

**Files:**
- Modify: `docs/superpowers/parity/checklist.md`

- [ ] **Step 1: Browser check** (scratch only; checksum `data/` and `data_demo/` before and after). Run the API from
  a scratch folder holding a copy of the demo as `data_demo` and an empty-ish `data`. Headless Chromium checks:
  1. Live: no demo button. 2. Demo: "Reset demo data" shows; Cancel closes the confirmation and nothing is posted.
  3. Add a group on the Groups screen, scope to it, Reset → scope is All, the group is gone from the rail, Dashboard
  shows the three demo portfolios, Attribution on Demo Brokerage has a chart. 4. Delete the scratch `data_demo`
  entirely → button reads "Set up demo data", one click rebuilds, no confirmation. 5. Stop the API, Reset → inline
  error, rail still usable. 6. No page errors; no horizontal overflow at 400 px.
- [ ] **Step 2: Suite against a reset demo.** In a scratch `git worktree` of HEAD: copy the current `data_demo`
  in, run the full suite (baseline for that tree), then `uv run python -c "from src import demo; demo.reset();
  demo.seed()"` there and run it again. Record the failures that differ. Remove the worktree. Do not fix them.
- [ ] **Step 3: Docs.** Checklist: "Live/demo dataset: seed and reset" → `ported, verified (plan 2f)`, behaviour
  changes (metrics calculated on seed in every client; betas kept; no seed on switch), a "Verified in plan 2f"
  section with the checks, and the suite-after-reset findings.
- [ ] **Step 4: Full suite** `uv run --extra dev python -m pytest -q` — Expected: only the 3 baseline failures in
  `tests/test_database.py`.
- [ ] **Step 5: Commit** `docs: mark demo reset ported`.
