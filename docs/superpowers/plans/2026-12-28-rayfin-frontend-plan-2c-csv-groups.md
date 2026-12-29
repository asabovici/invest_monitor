# Rayfin Front End, Plan 2c: CSV import and portfolio groups

## Context

The Rayfin app (`web/`) is replacing Streamlit. Two sidebar features still exist only there: importing a portfolio from CSV (`src/app.py:489-499`) and managing groups (`src/app.py:522-588`). The API routes exist, but they have gaps that a browser client would expose, so the backend is fixed first, as in plan 2b.

Gaps found by reading the code (not yet reproduced; the failing tests in tasks 1 and 2 will do that):

- **CSV import can half-write.** `Ingester.load_portfolio_from_csv` saves each asset as it loops, so a bad `Type` on row 5 leaves rows 1-4 in the security master.
- **CSV import has poor failure modes.** A missing column is a `KeyError` (500), text such as `1,000` is a `TypeError` (500), quantity 0 divides by zero, a repeated ticker makes two position rows, and a header-only file empties an existing portfolio.
- **Re-import can lose data.** An absent or blank `Sector` or `Currency` overwrites the stored value. A numeric ticker such as `0700` is read as `700`.
- **Import silently replaces** an existing portfolio's positions.
- **Group names are not validated.** `..` would turn `DELETE /groups/..` into `DELETE /`, a `/` makes a group unreachable, and `Tax` and `tax` can coexist.

## Scope

**In:** CSV import, and group create, description, members and delete.

**Out:** the group filter and combined view on the dashboard. It is a separate checklist row, and the screen endpoints only accept a single `portfolio` today, so it needs new API work. It would be the next plan.

## Behaviour choices (say if you want any different)

1. A CSV is checked in full before anything is written, and refused with row numbers if anything is wrong.
2. Repeated tickers are refused, not merged. `PUT /positions` already does this.
3. Quantity must be above 0 and cost 0 or more, so short positions are refused. This also applies to the CLI and Streamlit, which share the service.
4. Importing over an existing portfolio needs a confirmation in the new app. The CLI and Streamlit still replace without asking.
5. Replacing positions leaves the trade history alone, as today. The confirmation says so.

## Tasks

Work on a new branch, `feature/csv-import-groups`, from `develop`. Write tests first and commit after each task. First save this plan as `docs/superpowers/plans/2026-12-28-rayfin-frontend-plan-2c-csv-groups.md`, and record the test-suite baseline (earlier plans expected 3 known failures in `tests/test_database.py`).

### 1. Safe CSV import

Files: `src/services/portfolios.py`, `src/data/ingestion.py`, `src/services/schemas/portfolio.py`, `src/api/routers/portfolios.py`, and both `test_portfolios_mutations.py` files.

- Extend `_check_csv_tickers` into `_check_csv`. It requires `Ticker, Name, Type, Quantity, CostBasis` and at least one data row. It checks for blank names and tickers, valid `AssetType`, finite numbers in range, repeated tickers ignoring case, and constituent weights that are numeric and match the constituents in number.
- The error lists the first 5 problems with file row numbers. It must avoid the phrases "not found", "does not exist" and "already exists", so that `src/api/errors.py` returns 400.
- In the ingester, read `Ticker` as text. When `Sector` or `Currency` is blank or absent, keep the stored value (`USD` for a new asset's currency).
- Add `replace_existing: bool = True` to `LoadCsvRequest` and the service function. When false and the name exists, raise "already exists" (409) before any write. The default keeps current clients working.
- Tests: each bad input returns 400 and leaves the assets, portfolios and positions tables unchanged; `0700` survives; a re-import keeps sector and currency; `replace_existing=false` gives 409 and changes nothing.

### 2. Safe group names

Files: new `src/services/names.py`, `src/services/portfolios.py`, `src/services/groups.py`, and both `test_groups.py` files.

- Move `_clean_name` and `_fold` to `names.py`, with a `kind` argument so messages read "Portfolio name…" or "Group name…". Portfolio messages stay the same.
- `create_group` uses it and refuses a name that differs only by case (409). The exact name still updates the description, which Streamlit and the CLI rely on.
- `set_group_members` drops repeated names.
- Tests: `..`, `a/b`, 65 characters and a case look-alike are refused; an exact re-create keeps members; repeated members are stored once.

### 3. API client (`web/packages/frontend/src/api.ts`)

- Add `importPortfolioCsv`, `fetchGroups`, `saveGroup`, `setGroupMembers` and `deleteGroup`, using the existing `get/post/put/del` helpers (add `put` if it is missing) and `seg()` for every path segment.
- `/groups` is already in the Vite proxy list. `tests/test_web_api_paths.py` checks the new paths.

### 4. Import card on the Portfolios screen (`views/Portfolios.tsx`)

- A file picker, plus a name that defaults to the file name without its extension. A hint lists the columns and says **CostBasis is the total for the position, not per share**.
- The first request sends `replace_existing: false`. On a 409, refetch the list. If that exact name exists, show a confirmation with its current position count, that its positions will be replaced, and that its trades are kept. Otherwise show the server's message.
- On success, update the list from the response, call `onChanged()` so the sidebar refreshes, and link to Positions. Controls are disabled while a request is pending.

### 5. Groups screen (new `views/Groups.tsx`, wired into `App.tsx`)

- A global screen, keyed by dataset like Portfolios. It has a create form (name, description) and a card per group with an editable description, a checkbox per portfolio, Save, and a Delete that needs a second click and says portfolios are not touched.
- Creating a name that is already listed is refused with a pointer to its card, so an empty description cannot overwrite the stored one.
- Loading, error and empty states follow `Portfolios.tsx`.

### 6. Verify and document

- Update `web/CLAUDE.md`, `src/api/CLAUDE.md`, `src/services/CLAUDE.md` and the two checklist rows, including the behaviour changes above.

## Verification

- `uv run --extra dev python -m pytest -q`: no failures beyond the recorded baseline.
- `cd web && npm run build && npm run typecheck && npm run lint`: clean.
- Playwright in headless Chromium against a **scratch copy of `data_demo`**, with the API started from a temp directory. Checksum the real `data/` and `data_demo/` before and after; they must not change.
  - Import: a new portfolio appears in the sidebar; a bad file shows row numbers and changes nothing; an existing name asks first, and Cancel changes nothing; a double-click sends one request.
  - Groups: create, edit description, set and clear members, and delete; `..` is refused; deleting a portfolio removes it from its group.
  - No horizontal overflow at 400 px and no page errors.
- Stop only the processes I started. Nothing is pushed, and no PR is opened, unless you ask.
