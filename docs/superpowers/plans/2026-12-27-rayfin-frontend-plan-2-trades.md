# Rayfin Front End, Plan 2: Trades (backend fixes and screen)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Trades screen in the Rayfin app that shows a portfolio's trade history and records new trades, on top of a trade-recording API that no longer corrupts positions.

**Architecture:** Fix `POST /trades` in the service layer first (date-ordered application, oversell guard, ticker upper-casing, security-master upsert), then add the screen. The screen calls FastAPI with the existing `get`/`post` helpers in `web/packages/frontend/src/api.ts`.

**Tech Stack:** FastAPI, pandas/parquet (`Database`), pytest; React 19 + Vite in `web/packages/frontend/`.

**Spec:** `docs/superpowers/specs/2026-12-27-rayfin-frontend-design.md` (gap item 11, and "Decisions from the builder review"). This is the first slice of its phase 3. Streamlit's Trade Blotter (`src/app.py:3258-3374`) keeps working.

## Global Constraints

- FastAPI is the only backend; no financial logic in TypeScript.
- New code uses only public `Database` methods and the service layer, so the later DuckDB swap needs no changes to it.
- Item 11 of the spec: back-dated trades are applied in date order, and unknown tickers are added to the security master as `Stock`. This changes `POST /trades` for existing clients and is not kept as an option.
- Verification that records trades uses the **demo** dataset (`data_demo`) only, never the live one. Python tests use temp data dirs.
- A ticker matches `^[A-Za-z0-9^=._-]{1,32}$` (`src/services/tickers.py`).
- Every router prefix stays in the Vite proxy; `/trades` already is.
- Commit messages end with the attribution lines in the session's system-reminder.

## Review Focus

1. A back-dated trade on a position that has an imported opening balance (positions with no trades behind them). A date-ordered replay would erase the balance. Expected: a 400 with a clear message, positions unchanged. Pinned in Task 1.
2. A SELL larger than the quantity held, or on a ticker not held. Today this is silently ignored or clamps to zero. Expected: 400, ledger and positions unchanged. Pinned in Task 1.
3. Two trades on the same date: order must follow `trade_id`, so a BUY then a SELL on one day works. Pinned in Task 1.
4. `aapl` and `AAPL` must be one position (Streamlit upper-cases; the API does not). Pinned in Task 2.
5. A 422 from the ticker pattern shows as a readable message in the form, not "[object Object]". Manual in Task 5.

---

### Task 1: Date-ordered recording and the oversell guard

**Files:**
- Modify: `src/database/database.py` (`record_trade`, `_apply_trade_to_positions` area), `src/services/trades.py`
- Test: `tests/services/test_trades.py`

**Interfaces:**
- Produces: `Database.record_trade(...)` keeps its signature and raises `ValueError` for the two rejected cases; `services.trades.record_trade(data_dir, body)` surfaces them as `ValueError` (the API maps messages without "not found"/"already exists" to 400).
- Rejection messages (tests match on these substrings): `"cannot sell"` for oversell, `"opening balance"` for back-dating over untracked quantity.

- [ ] **Step 1: Write failing tests** in `tests/services/test_trades.py`, using a temp data dir with one portfolio:
  - `test_backdated_buy_is_applied_in_date_order`: BUY 10 @100 on 2024-03-01, then BUY 10 @50 on 2024-01-01 (recorded second). Position is 20 shares at cost basis 75.0, the same as recording them in date order.
  - `test_backdated_sell_before_the_buy_is_rejected`: BUY 10 on 2024-03-01, then SELL 5 on 2024-01-01. `ValueError` containing `"cannot sell"`; trades and positions unchanged.
  - `test_same_day_trades_follow_trade_id`: BUY 10 then SELL 10 on the same date leaves no position; SELL 10 recorded first on that date is rejected.
  - `test_oversell_is_rejected_and_nothing_is_written`: position of 5, SELL 6 raises `"cannot sell"`; ledger length and position unchanged.
  - `test_sell_of_an_unheld_ticker_is_rejected`.
  - `test_backdating_over_an_opening_balance_is_rejected`: a position created with `update_positions_direct` (no trades), then a BUY dated earlier than an existing trade for that ticker raises `ValueError` containing `"opening balance"`; positions unchanged.
  - `test_in_order_trade_on_an_opening_balance_still_blends`: opening balance 10 @100 (no trades), then BUY 10 @200 dated today gives 20 @150 (today's behaviour must not regress).
- [ ] **Step 2:** Run `uv run --extra dev python -m pytest tests/services/test_trades.py -q`. Expected: the new tests FAIL (ordering and guards missing); existing tests pass.
- [ ] **Step 3: Implement.** In `Database.record_trade`, before writing: load the ledger rows for this `(portfolio_name, ticker)`.
  - If none are dated later than the new trade (or tie-broken after it), apply incrementally as today, after checking the oversell guard (SELL quantity must not exceed the held quantity, tolerance 1e-8).
  - Otherwise (back-dated): require that replaying the existing ledger rows for that ticker reproduces the stored position quantity within 1e-6; if not, raise `ValueError("… opening balance …")`. Then replay all rows including the new one, ordered by `(trade_date, trade_id)`, with the same blending and removal rules as `_apply_trade_to_positions`, rejecting any SELL that would go negative with `"cannot sell"`. Write the ledger and positions only after every check passes.
  - Keep one source of the blend arithmetic: refactor `_apply_trade_to_positions` and the replay to share a pure helper `_apply_one(qty, cost, side, quantity, price) -> (qty, cost)`.
- [ ] **Step 4:** Run the test file. Expected: all pass.
- [ ] **Step 5:** Run the full suite. Expected: `3 failed` (the known `tests/test_database.py` baseline) and everything else passing.
- [ ] **Step 6: Commit** `fix: apply back-dated trades in date order and reject oversells`.

### Task 2: Ticker normalisation and the security-master upsert

**Files:**
- Modify: `src/services/trades.py`
- Test: `tests/services/test_trades.py`

**Interfaces:**
- Consumes: Task 1's `Database.record_trade`.
- Produces: `services.trades.record_trade` upper-cases the ticker and, if the ticker is not in the assets table, adds it with `asset_type="Stock"` using the same `Database` call Streamlit uses at `src/app.py:3297-3307`.

- [ ] **Step 1: Write failing tests:** `test_unknown_ticker_is_added_to_the_security_master_as_stock`; `test_known_ticker_keeps_its_asset_type` (an ETF stays ETF); `test_lowercase_ticker_is_the_same_position` (record `aapl` after `AAPL`, one position of the summed quantity); `test_rejected_trade_does_not_add_the_asset` (an oversell of an unknown ticker leaves the assets table unchanged).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement** in `services.trades.record_trade`: normalise `ticker.upper()`, call `Database.record_trade` first, and only on success upsert the asset when missing.
- [ ] **Step 4:** Run the test file and the full suite. Expected as in Task 1.
- [ ] **Step 5: Commit** `fix: record_trade upper-cases tickers and adds unknown ones to the security master`.

### Task 3: API behaviour for the rejected cases

**Files:**
- Modify: `src/services/schemas/trade.py` only if a field description is needed
- Test: `tests/api/test_trades_route.py` (create)

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces: HTTP contract the screen relies on: `POST /trades` returns 201 with the updated `TradeList`; 400 with `{"detail": "<message>"}` for oversell and opening-balance back-dating; 404 for an unknown portfolio; 422 for a bad ticker.

- [ ] **Step 1: Write tests** using `TestClient(app)` and the `X-Data-Dir` header pointing at a temp copy of the demo dataset (follow `tests/api/test_performance_route.py`): `test_post_trade_returns_201_and_the_list`, `test_oversell_returns_400_with_message`, `test_backdate_over_opening_balance_returns_400`, `test_unknown_portfolio_returns_404`, `test_bad_ticker_returns_422`.
- [ ] **Step 2:** Run. Expected: the 400/404/422 tests fail or pass depending on the errors map; fix `src/api/errors.py` only if a message maps to the wrong status (a message containing "cannot sell" or "opening balance" must give 400).
- [ ] **Step 3:** Run the file and the full suite. Expected as before.
- [ ] **Step 4: Commit** `test: POST /trades status codes`.

### Task 4: The Trades screen

**Files:**
- Create: `web/packages/frontend/src/views/Trades.tsx`
- Modify: `web/packages/frontend/src/api.ts`, `web/packages/frontend/src/App.tsx`, `web/CLAUDE.md`

**Interfaces:**
- Consumes: Task 3's contract.
- Produces in `api.ts`: `interface TradeRow { trade_id: number; portfolio_name: string; ticker: string; side: 'BUY' | 'SELL'; quantity: number; trade_price: number; trade_date: string }`, `interface TradeList { trades: TradeRow[] }`, `fetchTrades(portfolio: string, dataDir?: string): Promise<TradeList>` (`GET /trades?portfolio_name=`), `recordTrade(body: RecordTradeBody, dataDir?: string): Promise<TradeList>` (`POST /trades`).
- Error messages: make the error parsing in `api.ts` turn a FastAPI 422 `detail` list into one readable string (joined `loc: msg`) instead of `String(body.detail)`.

- [ ] **Step 1:** Add the types and the two fetchers; run `uv run --extra dev python -m pytest tests/test_web_api_paths.py -q`. Expected: PASS (it checks the new paths against the app).
- [ ] **Step 2:** Build `Trades.tsx` following `Stress.tsx`: `NeedsPortfolio what="Trades"` when unscoped; otherwise a form (ticker text, side toggle using the `seg` buttons, quantity, price, date defaulting to today) above a history table, newest first, with columns Date, Ticker, Side, Quantity, Price, Value. Ticker is upper-cased as typed and checked against the pattern before submit. On success the returned list replaces the table; on failure the message shows inline above the form. The form disables while submitting. A note says what recording does: it adds to the ledger, blends cost basis on a BUY, and an unknown ticker is added to the security master as a Stock.
- [ ] **Step 3:** Wire it into `App.tsx` (view id `trades`, nav entry, title). Add the row to the screens table in `web/CLAUDE.md`.
- [ ] **Step 4:** Run `cd web && npm run build && npm run lint && npm run typecheck`. Expected: build and typecheck clean, lint exit 0.
- [ ] **Step 5: Commit** `feat: Trades screen`.

### Task 5: Verify in the browser against the demo dataset

**Files:**
- Modify: `docs/superpowers/parity/checklist.md`

**Interfaces:** none.

- [ ] **Step 1:** Start `uv run invest-monitor serve` and `cd web && npm run dev`. With Playwright in a scratch directory outside the repo, switch to Demo, scope to a demo portfolio, and: record a BUY (table and form update); try an oversell (readable 400 message, table unchanged); try `bad ticker!` (readable 422 message); record a lowercase ticker (shows upper-case, one position). Check no horizontal page overflow at 400 px.
- [ ] **Step 2:** Confirm no live data changed: `git status` shows nothing under `data/`, and the live trades file's modified time is unchanged.
- [ ] **Step 3:** Mark the Trades rows in the parity checklist `ported, verified` and note the two behaviour changes. Commit `docs: mark Trades ported`.
- [ ] **Step 4:** Stop the servers you started.

---

**Done when:** the Trades screen records and lists trades in the demo dataset, every Review Focus line is pinned or checked, the full suite shows only the three known failures, and the build, lint and typecheck pass. Streamlit's Trade Blotter is unchanged.
