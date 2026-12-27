# Replace Streamlit with a Rayfin front end (local)

Status: draft for approval. Date: 2026-12-27.

## Intent

Retire the Streamlit dashboard (`src/app.py`, 3,655 lines) and run the whole
UI as a Rayfin-scaffolded React app on a developer machine, using
`rayfin-local`. The FastAPI app in `src/api/` stays the only backend.
The user wants everything Streamlit does to move; Streamlit is removed only
once the new app does all of it.

Separately, the backend's storage moves from parquet files to DuckDB. That is
its own spec: it sits behind the `Database` class and does not change the API
contract, so it is independent of this work.

## Goals

- Every Streamlit view and action is available in the new app (inventory below).
- All data and calculation come from FastAPI. No financial logic is written in TypeScript.
- Runs locally: `uv run invest-monitor serve` + `rayfin-local serve`.
- The live/demo dataset switch, per-portfolio scope and URL-hash deep links work as on the abandoned React branch.

## Non-goals

- Deploying to Fabric, Rayfin sign-in, or hosting FastAPI publicly.
- Using Rayfin entities, its data API, functions or connectors. Rayfin's
  database is SQLite locally and MSSQL/Postgres on Fabric, with no documented
  way to swap it, and its functions are TypeScript only (250 s limit), so the
  numpy/Monte Carlo logic cannot run there.
- Putting data into Rayfin's SQLite.
- The DuckDB migration (separate spec).

## Anti-goals

- Streamlit deleted before parity, or a period with two UIs that disagree on a write.
- Business logic duplicated in the front end because an endpoint was missing.
- A front end that calls `src/` modules around the service layer, which is what Streamlit does in about a dozen places.

## Approaches considered

- **A. Rayfin app calling FastAPI with `fetch` (chosen, local only).** Rayfin supplies
  scaffold, dev server and project layout. Data comes from FastAPI through the
  Vite proxy.
- **B. Rayfin functions proxying FastAPI.** Adds a hop, the 250 s / 30 MiB
  limits, and needs FastAPI publicly reachable from Fabric. Only worth it if
  Rayfin sign-in must sit in front of the API. Not chosen: local only.
- **C. Move data into Rayfin entities.** Duplicates data and cannot run the
  numpy/Monte Carlo code. Rejected.

## Constraints

- Rayfin's SDK data/functions clients are for Rayfin's own services; the app calls FastAPI with plain `fetch`.
- Every FastAPI router prefix must be in the Vite proxy list or the view reports the API as down while it is healthy (a known trap on the earlier React branch).
- Streamlit has no streaming. Agent chat and jobs are single blocking calls, and the API has the same shape. Keep that for v1.
- Agent sessions are process-local in the API; chat history exists only in the client.
- `trades.parquet` has no fees or currency. Cash is a ticker, not a ledger.

## What Streamlit does today, and the API gap

Already on the API (screens only): portfolios list/detail/create/delete/CSV
import, positions replace, groups CRUD and membership, trades list and record,
price history and collect, metrics refresh, reports (exposure, risk, income,
attribution, correlation), stress scenarios, benchmarks, production jobs
(list, run, run-due, enable, runs), agents (sessions, messages, prime),
summaries (list, save from session).

Needs new API work before its screen can exist (from the inventory):

1. Security master: read, edit, add.
2. Fund holdings upload and snapshot delete; fund profile fetch, view, delete.
3. ETF look-through expansion (exposure, dashboard, overview).
4. Wealth projection: Monte Carlo, scenario presets, correlation overrides. Today this is numpy inline in `app.py:1738-1819` and must move into a service.
5. systemd scheduler install/uninstall/preview.
6. Demo mode toggle, seed and reset (today only the `X-Data-Dir` header).
7. Add a single position (today Streamlit writes the DB directly and calls a private method).
8. Combined-portfolio and dashboard aggregates.
9. Cumulative and daily return series.
10. Trade correct/insert/delete (not in Streamlit either, but the Data Agent has it; optional).
11. Trade recording must add unknown tickers to the security master and apply back-dated trades in date order (today only Streamlit does the first, and the API's incremental path does neither).

Also known gaps, deliberately not parity work: Data Agent chat tab and trading
graph UI exist on the API but never in Streamlit; they are optional extras.

## Screen inventory to deliver

Sidebar: dataset (live/demo/reset), open/import/create/delete portfolio,
groups, refresh metrics, collect prices.
Multi-portfolio dashboard: group filter and combined view, KPIs and summary,
aggregate exposure with look-through, risk comparison and drawdown, income,
attribution and benchmarks, wealth projection, agent chat (Risk, Wealth,
Research, PM, CIO) with past-context priming, save summary, clear.
Production: jobs, run due, enable, run one, schedule (systemd), recent runs, issues.
Single portfolio, nine tabs: Overview, Price History, Exposure, Risk, Sector
Stress, Income, Positions, Security Master, Trades, Look-through.

## Proposed phasing (the builder may reorder)

0. **Spike.** Scaffold with `npm create @microsoft/rayfin@latest`, confirm `rayfin-local serve` runs with no entities, with `fetch` reaching FastAPI through the Vite proxy. Decide where the app lives in the repo.
1. Shell: scope, dataset switch, hash routing, API client, error states.
2. Read-only screens that already have endpoints.
3. API gap work, each item with its screen, in the order above.
4. Agent chat and summaries.
5. Production and scheduler.
6. Parity check against the inventory, then retire Streamlit.

## Calls I made (to confirm)

- Approach A, chosen because the app is local only.
- **Decided by the user:** the earlier React screens on `feature/new-front-end` (ten screens, hand-built SVG charts, the colour-token system) are the starting point, not a rewrite. The plan ports them into the Rayfin scaffold, so phases 1 and 2 are porting work rather than new construction. The branch is committed, so it is the source to port from.
- The new app is a new top-level folder in this repo (not a separate repo), and `frontend/` is either replaced or reused. To settle during the spike.
- The Data Agent chat tab is optional, since Streamlit never had it.

## Decisions from the builder review (my calls, marked; change any)

- **Parity bar (my call).** A manual checklist against the inventory above, plus a side-by-side check of the headline numbers (portfolio value, VaR, total return, income projection) between Streamlit and the new app on the live dataset. A Streamlit behaviour that is broken or awkward may be changed, with a one-line note in the checklist. Streamlit is deleted only after the checklist is fully ticked.
- **Behaviour of the API gap items (my call).**
  - Item 4 (wealth projection): same method and parameters as `app.py:1738-1819`, moved into a service. Results are random, so they match Streamlit's distribution, not its exact numbers. The service takes an optional seed for tests.
  - Item 11 (trades): back-dated trades are applied in date order and unknown tickers are added to the security master as Stock. This changes `POST /trades` for existing clients; I judge it a bug fix, since the old path could leave positions different from a ledger replay. It is not kept as an option.
  - Item 6 (demo): seed and reset act only on the demo dataset (`data_demo/`) and refuse the live one.
- **DuckDB sequencing (my call).** New endpoints use the service layer and public `Database` methods only, no private methods or file-level access, so the DuckDB swap needs no changes to them. The swap itself is a separate spec and is not scheduled in this one.
- **Two UIs during the transition (my call).** Streamlit and the new app may both run against the same data dir. The anti-goal is about divergent write logic, and that is prevented by both going through the same service layer. There is no locking and no read-only mode for Streamlit.
- **If the spike fails (my call).** Stop and report what failed. Whether to fall back to plain Vite and React, which drops Rayfin entirely, is your decision.
- **Local safety (my call).** FastAPI binds to localhost, with no auth. The systemd install in the UI shows the unit file text and needs an explicit confirm before anything is written.

## Left to the builder

Folder layout, component structure, state management, charting approach,
the exact shape of each new endpoint, test strategy, and whether `rayfin-local`
needs a minimal `rayfin.yml` to start.

## Open risks

- Unknown whether `rayfin-local serve` starts without entities or functions; the spike answers it.
- The rayfin.ai documentation was read through a summarizer; template code and package metadata were read directly.
