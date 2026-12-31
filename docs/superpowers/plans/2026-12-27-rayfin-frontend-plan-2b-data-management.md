# Rayfin Front End, Plan 2b: Positions, Security Master, Portfolios

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Three screens in the Rayfin app that replace Streamlit's Positions tab, Security Master tab, and New/Delete portfolio controls, on top of API changes that stop those edits destroying data.

**Architecture:** Fix the backend first (a bug that wipes income rates, a delete that leaves orphans, then per-position and per-asset endpoints that touch only what they are asked to), then the API client, then the three screens. Services use public `Database` methods only (spec: DuckDB sequencing).

**Tech Stack:** FastAPI, pandas/parquet (`Database`), pytest; React 19 + Vite in `web/packages/frontend/`.

**Spec:** `docs/superpowers/specs/2026-12-27-rayfin-frontend-design.md`, gap items 1 (security master), 7 (single position), and the existing portfolio create/delete routes. Streamlit's tabs (`src/app.py:3041-3257`, `501-520`, `639-648`) keep working.

## Decided by you (2026-12-28)

1. **Deleting a portfolio deletes everything for it** (Task 2): the portfolio, its positions, its trade history, its group memberships, and its derived metric and attribution rows. It is irreversible and there is no backup (the Data Agent's audit and backup code is not in this branch), so the screen makes you type the portfolio's name to confirm and lists what will go. Re-creating the same name starts clean.
2. **`PUT /portfolios/{name}/positions` touches only position data** (Task 1). It no longer writes the assets table at all. Today it resets `income_rate` to 0, `payment_frequency` to 1 and drops composite constituents for every ticker in the payload (verified on a temp data dir: VTI 0.975 quarterly became 0.0, a fund's two constituents became none), and Streamlit's Save uses the same service. A ticker that is not in the security master is now refused with a 400 naming it; add it in the security master (or through the add-position endpoint of Task 3) first. Streamlit's Save only sends tickers that already exist (`src/app.py:3093-3102`), so it is unaffected.

## Global Constraints

- FastAPI is the only backend; no financial logic in TypeScript.
- Services call public `Database` methods only (no `_private` methods, no file paths). New public methods are listed in Task 3.
- A ticker matches `^[A-Za-z0-9^=._-]{1,32}$` (`src/services/tickers.py`) and is upper-cased on every write path, as trades are.
- Asset types are `AssetType` in `src/models.py`: Stock, Bond, ETF, Fund, Cash, CD, Crypto. Payment frequency is one of 1, 2, 4, 12. Cost basis is per share.
- Verification that writes uses a **scratch copy of `data_demo`**, never `data/` or the tracked `data_demo/`; checksum the real files before and after (Task 9). Python tests use `tmp_path` and always send `X-Data-Dir`.
- Every new router prefix is added to the Vite proxy list; `/assets` is new.
- Commit messages end with the attribution lines in the session's system-reminder.

## Review Focus

1. A position write (PUT, add, edit) must never change an existing asset's `income_rate`, `payment_frequency` or constituents, and PUT must write nothing to the assets table. Pinned in Tasks 1, 3, 4.
2. Delete a portfolio, then create one with the same name: it must start with no trades and no group memberships. Pinned in Task 2.
3. Names that break paths: `/`, `\`, control characters and more than 64 characters are refused on create; names with `&`, `%`, `?`, `#` and spaces must round-trip through delete and the hash route. Pinned in Tasks 2 and 9.
4. Editing a quantity to 0 or negative (use delete instead), a non-finite number, a ticker in lower case, and a ticker the portfolio does not hold. Pinned in Task 3.
5. A position edited here is outside the ledger, so a later back-dated trade in that ticker is refused with "outside the ledger". The screen must say so. Checked in Task 9.
6. Double-click on Save or Delete, and a slow reply landing after the scope changed. Fixed by remounting per scope and disabling controls while a request is pending; checked in Task 9.

---

### Task 1: PUT positions touches only position data

**Files:**
- Modify: `src/services/portfolios.py` (`update_positions`), `src/services/schemas/portfolio.py` (docstring on `PositionInput`), `src/api/CLAUDE.md` or `src/services/CLAUDE.md` where PUT is described
- Test: `tests/services/test_portfolios.py`, `tests/api/test_portfolios_mutations.py`

**Interfaces:**
- Produces: `update_positions(data_dir, name, positions)` keeps its signature. It never calls `Database.add_asset` and never reads `asset_type`, `name`, `sector` or `currency` from the payload (the fields stay in `PositionInput` so existing clients still validate; the docstring says they are ignored). A ticker missing from the assets table raises `ValueError("Unknown ticker(s): X, Y. Add them to the security master first.")` (a 400) before anything is written.

- [ ] **Step 1: Write failing tests** on a temp data dir: `test_put_positions_keeps_income_rate_and_frequency` (asset VTI with `income_rate=0.975`, `payment_frequency=4`, sector `Blend`; PUT it with only ticker, quantity and cost; all three unchanged); `test_put_positions_keeps_constituents`; `test_put_positions_ignores_payload_asset_fields` (an ETF sent as `Stock` with another name stays as stored); `test_put_positions_writes_no_asset_row` (the assets frame is equal before and after); `test_put_positions_rejects_unknown_ticker_and_writes_nothing` (positions unchanged, message names the ticker); `test_put_positions_streamlit_shape_still_works` (a payload built as `src/app.py:3093` builds it); an API test that the unknown ticker is a 400.
- [ ] **Step 2:** Run `uv run --extra dev python -m pytest tests/services/test_portfolios.py tests/api/test_portfolios_mutations.py -q`. Expected: the new tests FAIL (the last service test may already pass).
- [ ] **Step 3: Implement.** Read the assets with `db.get_all_assets()` once, collect unknown tickers, raise if any, then build each `Position` from the stored asset row (name, type, sector, currency, income rate, frequency, constituents) and call `db.save_portfolio` only. Grep the repo for other callers of `update_positions` and record them in the ledger.
- [ ] **Step 4:** Run both files, then the full suite. Expected: all pass except the 3 known `tests/test_database.py` failures.
- [ ] **Step 5: Commit** `fix: PUT positions writes positions only; unknown tickers are refused`.

### Task 2: Portfolio names and a complete delete

**Files:**
- Modify: `src/services/portfolios.py` (`create_portfolio`), `src/database/database.py` (`delete_portfolio`)
- Test: `tests/services/test_portfolios.py`, `tests/api/test_portfolios_mutations.py`

**Interfaces:**
- Produces: `create_portfolio` raises `ValueError` (400) for a name containing `/`, `\` or a control character, or longer than 64 characters, with the messages `Portfolio name cannot contain / or \ or control characters` and `Portfolio name is limited to 64 characters`. `Database.delete_portfolio(name)` removes that portfolio's rows from every table `Database` manages that is keyed by portfolio name: `portfolios`, `positions`, `trades`, `portfolio_groups`, `daily_portfolio_metrics`, `daily_attribution`. Other portfolios' rows are untouched. `daily_security_metrics` has no portfolio column. The old April files `portfolio_returns.parquet` and `portfolio_risk.parquet` are not managed by `Database`; grep for readers and note in the ledger that they are left alone.

- [ ] **Step 1: Write failing tests:** `test_create_rejects_slash_backslash_control_and_long_names`; `test_create_accepts_spaces_ampersand_percent_hash_question` ("A&B 100% #1?" creates, and the API test fetches it by its URL-encoded name); `test_delete_removes_every_trace_of_the_portfolio` (seed rows for P1 and P2 in all six tables, delete P1, P1 has no rows in any, P2's rows are all intact); `test_recreated_portfolio_starts_empty` (trade, group membership and metric row, delete, create the same name: `list_trades` is empty, no group lists it, no metric rows).
- [ ] **Step 2:** Run the two files. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the name checks in the service and the extra deletes in `Database.delete_portfolio`; use public helpers where `Database` has them, otherwise filter the parquet inside `Database`. Update the `Database.delete_portfolio` docstring and `src/database/CLAUDE.md` (the trade ledger is append-only except when its portfolio is deleted).
- [ ] **Step 4:** Run both files and the full suite. Expected as Task 1.
- [ ] **Step 5: Commit** `fix: portfolio names that break paths are refused; delete removes every trace of a portfolio`.

### Task 3: Per-position endpoints

**Files:**
- Modify: `src/database/database.py`, `src/services/portfolios.py`, `src/services/schemas/portfolio.py`, `src/api/routers/portfolios.py`
- Test: `tests/services/test_portfolios.py`, `tests/api/test_portfolios_mutations.py`

**Interfaces:**
- Produces on `Database` (public): `get_position(portfolio_name, ticker) -> tuple[float, float] | None` (quantity, cost per share), `set_position(portfolio_name, ticker, quantity, cost_basis) -> None` (removes the row when quantity is at or below 1e-8), `add_to_position(portfolio_name, ticker, quantity, cost_basis) -> None` (average-cost blend, no ledger row; the same arithmetic as a BUY).
- Produces in the service, each returning `PortfolioDetail`: `add_position(data_dir, name, body: AddPositionRequest)`, `update_position(data_dir, name, ticker, body: UpdatePositionRequest)`, `delete_position(data_dir, name, ticker)`.
- Schemas: `AddPositionRequest {ticker: Ticker, quantity: float > 0, cost_basis_per_share: float >= 0, name?: str, asset_type?: str, sector?: str, currency?: str}`; `UpdatePositionRequest {quantity?: float > 0, cost_basis_per_share?: float >= 0}` with at least one field; all numbers reject NaN and infinity.
- Routes: `POST /portfolios/{name}/positions` (201), `PATCH /portfolios/{name}/positions/{ticker}`, `DELETE /portfolios/{name}/positions/{ticker}`; all return `PortfolioDetail`. Unknown portfolio or unheld ticker is 404 ("does not exist" / "not held"); unknown asset type is 400.
- Behaviour: tickers are upper-cased; adding a ticker already held blends average cost; adding an unknown ticker requires `name` and `asset_type` and creates the asset, adding a known one ignores asset fields (Streamlit's rule); none of the three touches an existing asset row.

- [ ] **Step 1: Write failing tests:** blend (10 @ 100 plus 10 @ 200 gives 20 @ 150); upper-casing (`aapl` adds to `AAPL`); add of an unknown ticker without `name`/`asset_type` is 400; add of a known ticker leaves its income rate and constituents (Review Focus 1); PATCH changes only the fields sent; PATCH quantity 0, negative, `NaN` is 422; PATCH or DELETE of an unheld ticker is 404; DELETE removes only that row; every route is 404 for an unknown portfolio; a PATCH leaves the trade ledger untouched.
- [ ] **Step 2:** Run the two files. Expected: FAIL.
- [ ] **Step 3: Implement** the three `Database` methods (reuse `_apply_one` and the existing position writer), the service functions and the routes. Routers stay thin.
- [ ] **Step 4:** Run both files and the full suite. Expected as Task 1.
- [ ] **Step 5: Commit** `feat: add, edit and delete a single position`.

### Task 4: Security master endpoints

**Files:**
- Create: `src/services/assets.py`, `src/services/schemas/asset.py`, `src/api/routers/assets.py`
- Modify: `src/api/main.py` (include the router), `src/api/CLAUDE.md` (table row), `web/packages/frontend/vite.config.ts` (proxy prefix `/assets`)
- Test: `tests/services/test_assets.py`, `tests/api/test_assets_route.py`

**Interfaces:**
- Produces: `AssetRow {ticker, name, asset_type, currency, sector, income_rate, payment_frequency}`; `AssetList {assets: list[AssetRow]}`; `CreateAssetRequest` (ticker, name required, asset_type required, currency default `USD`, sector default empty, income_rate default 0 and 0..10000, payment_frequency default 1 and one of 1, 2, 4, 12); `UpdateAssetRequest` (any of name, asset_type, currency, sector, income_rate, payment_frequency; ticker is the key and cannot change).
- Routes: `GET /assets` sorted by ticker; `POST /assets` (201; 409 "already exists"); `PATCH /assets/{ticker}` (404 "does not exist"). No delete: an asset in use would orphan positions, and Streamlit has none.
- Service: `list_assets(data_dir)`, `create_asset(data_dir, body)`, `update_asset(data_dir, ticker, body)`. An update rewrites only that asset's row (read with `get_all_assets`, write with `update_assets_direct`), so constituents are untouched.

- [ ] **Step 1: Write failing tests:** list, create, duplicate is 409 (also `aapl` vs `AAPL`); update changes only the fields sent; update keeps a composite fund's constituents (Review Focus 1); bad asset type, payment frequency 3, income rate -1 and 10001, empty name are 400 or 422; unknown ticker is 404; `/assets` appears in the Vite proxy list (`tests/test_frontend_proxy.py` goes red until the prefix is added).
- [ ] **Step 2:** Run the new files and `tests/test_frontend_proxy.py`. Expected: FAIL.
- [ ] **Step 3: Implement** service, schemas, router, mount it, add the prefix, add the docs row.
- [ ] **Step 4:** Run those files and the full suite. Expected as Task 1.
- [ ] **Step 5: Commit** `feat: security master endpoints`.

### Task 5: API client

**Files:**
- Modify: `web/packages/frontend/src/api.ts`
- Test: `tests/test_web_api_paths.py` (existing, must pass unchanged)

**Interfaces:**
- Consumes: Tasks 2 to 4 routes.
- Produces in `api.ts`: request helpers named `put`, `patch` and `del` beside `get` and `post`, sharing one send-and-parse path with `errorDetail`; `del` and any response with status 204 or an empty body return `undefined` instead of calling `res.json()`. Exports: `fetchPortfolioDetail(name)`, `createPortfolio(name)`, `deletePortfolio(name)`, `addPosition(name, body)`, `updatePosition(name, ticker, body)`, `deletePosition(name, ticker)`, `fetchAssets()`, `createAsset(body)`, `updateAsset(ticker, body)`, each taking an optional trailing `dataDir`, with types `PortfolioDetail`, `PositionView`, `AssetRow`, `AddPositionBody`, `CreateAssetBody`. Path segments are `encodeURIComponent`-ed.

- [ ] **Step 1:** Add the helpers, types and wrappers. Use the exact helper-call spellings the contract test parses (`get<T>(`/x`)`, `patch<T>(`/x/${...}`)`).
- [ ] **Step 2:** Run `uv run --extra dev python -m pytest tests/test_web_api_paths.py tests/test_frontend_proxy.py -q`. Expected: pass (every path is a mounted route).
- [ ] **Step 3:** Run `cd web && npm run build && npm run typecheck`. Expected: clean.
- [ ] **Step 4: Commit** `feat: api client for positions, assets and portfolios`.

### Task 6: Positions screen

**Files:**
- Create: `web/packages/frontend/src/views/Positions.tsx`
- Modify: `web/packages/frontend/src/App.tsx` (view `positions`, nav entry, title, `key` per `dataDir|portfolio` as for Trades), `web/CLAUDE.md` (screens row)

**Interfaces:**
- Consumes: Task 5. Needs a portfolio (`NeedsPortfolio what="Positions"`).

- [ ] **Step 1:** Build the screen following `Trades.tsx`: a table of the portfolio's positions (ticker, name, type, quantity, cost per share, value at cost) where quantity and cost are editable per row with a Save button and a Delete button that asks for a second click; an add form (ticker, quantity, cost per share) that, when the ticker is not in `fetchAssets()`, also asks for name, type and sector. Every button is disabled while its request is pending; errors show inline as in Trades. A note says edits and adds here do not create trades, so a later back-dated trade in that ticker is refused.
- [ ] **Step 2:** Run `cd web && npm run build && npm run typecheck && npm run lint`. Expected: clean, lint exit 0.
- [ ] **Step 3: Commit** `feat: Positions screen`.

### Task 7: Security master screen

**Files:**
- Create: `web/packages/frontend/src/views/SecurityMaster.tsx`
- Modify: `web/packages/frontend/src/App.tsx` (view `securities`, nav entry, title), `web/CLAUDE.md`

- [ ] **Step 1:** A global screen (works under All portfolios): a table of assets with per-row edit (name, type, currency, sector, income rate, payment frequency) and Save, plus an add form. A hint beside income rate gives the unit by type (dollars per share per payment for Stock, ETF, Fund and Crypto; annual percent for Bond, CD and Cash, as Streamlit states). No delete. Search box filters by ticker or name. Same pending and error handling as Positions.
- [ ] **Step 2:** `npm run build && npm run typecheck && npm run lint`. Expected: clean.
- [ ] **Step 3: Commit** `feat: Security master screen`.

### Task 8: Portfolios screen and a live rail

**Files:**
- Create: `web/packages/frontend/src/views/Portfolios.tsx`
- Modify: `web/packages/frontend/src/App.tsx` (view `portfolios`, nav entry, title, and a reload hook for the rail list), `web/CLAUDE.md`

- [ ] **Step 1:** A global screen: a list of every portfolio (including empty ones, which the rail hides) with position count and cost; a create form; a delete button that opens a confirmation stating exactly what is removed (positions, trade history, group memberships, and the derived metric and attribution rows) and that it cannot be undone, and requires typing the portfolio's name. After a create or delete the rail refetches its list; if the deleted portfolio was the current scope, the scope resets to All.
- [ ] **Step 2:** `npm run build && npm run typecheck && npm run lint`. Expected: clean.
- [ ] **Step 3: Commit** `feat: Portfolios screen`.

### Task 9: Verify in the browser, update the checklist

**Files:**
- Modify: `docs/superpowers/parity/checklist.md`, `src/api/CLAUDE.md`

- [ ] **Step 1:** Checksum `data/*.parquet` and `data_demo/*.parquet` (name and mtime). Start the API from a temp working directory whose `data/` is a copy of `data_demo`, and the UI with `npm run dev` (record the process ids). With Playwright in the scratchpad: create a portfolio named `A&B 100% #1?`, scope to it via the hash route, add an unknown ticker (asset form appears), add a known ticker twice (cost blends), edit a quantity, try quantity 0 (readable error), delete a position (second click), edit an asset's income rate in the security master, confirm a position PUT-free edit leaves it, delete the portfolio with the wrong name typed (refused) then the right one, re-create it and confirm it is empty and has no trades, check no horizontal overflow at 400 px, check double-click on Save sends one request.
- [ ] **Step 2:** Stop the processes you started by id. Checksum again; the real files must match.
- [ ] **Step 3:** Mark the Positions, Security Master, New portfolio and Delete portfolio rows `ported, verified` in the checklist, with the two behaviour changes. Update the `src/api/CLAUDE.md` endpoint table. Commit `docs: mark positions, security master and portfolio management ported`.

---

**Done when:** the three screens work against the scratch demo copy, every Review Focus line is pinned or checked, the full suite shows only the three known failures, build, typecheck and lint pass, the real data checksum is unchanged, and Streamlit's tabs behave as before (apart from the Task 1 and Task 2 fixes).
