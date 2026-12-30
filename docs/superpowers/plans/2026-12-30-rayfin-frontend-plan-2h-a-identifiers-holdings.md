# Identifiers and Fund Holdings Implementation Plan (plan 2h-a)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** CUSIP, ISIN and an EDGAR id on every asset, fund holdings fetched from SEC N-PORT and stored as dated
snapshots, and a Fund holdings screen that replaces Streamlit's Look-through tab. This is the first of three plans for
the look-through spec. Plan 2h-b covers symbols and underlying prices; plan 2h-c covers the model, the switch,
Exposure and Risk.

**Architecture:**
- Identifier validation is a framework-free domain module (`src/identifiers.py`) used by the schemas, the CSV import
  and the EDGAR adapter.
- `src/data/edgar.py` wraps `edgartools` behind a small client that tests replace with a fake.
- `src/data/fund_holdings_refresh.py` holds the refresh and backfill logic. The production job and the new
  `services/fund_holdings.py` both call it.
- The `fund_holdings` table gains columns and a `source`. Existing `Database` readers default to CSV rows only, so
  Streamlit is unaffected.

**Tech Stack:** Python 3.12, pandas, edgartools (new dependency), FastAPI, pydantic; React 19 + TypeScript (Vite via
rayfin-local).

**Spec:** `docs/superpowers/specs/2026-12-30-look-through-design.md` (sections "Security master: identifiers", "Fund
holdings", "Jobs" (holdings job only), "SEC identity", "API" (fund holdings and security master), "Screens" (Fund
holdings, Security master), and "Constraints" (Demo)).

Not in this plan: the "% priced" column on Fund holdings (plan 2h-b, once underlyings have prices) and the
profile as-of fix in `exposure._load_profiles` (plan 2h-c).

## Global Constraints

- Service layer: no `fastapi`/`click`/`streamlit` imports; `ValueError` phrasing per `src/services/CLAUDE.md`
  ("not found"/"does not exist" → 404, "already exists" → 409, else 400). Database access only via `_get_db`.
- **Streamlit keeps working and keeps its numbers.** `Database.get_fund_holdings`, `list_fund_holdings_dates`,
  `delete_fund_holdings` and `list_funds_with_holdings` behave as today for callers that pass no new arguments: CSV
  rows only.
- **The SEC identity is read from `EDGAR_IDENTITY` in the environment** (`.env`, loaded by `src/env.py`). It never
  appears in a committed file, test or fixture. Tests use `"Test Client test@example.com"`.
- Tests never reach the network: EDGAR access goes through `EdgarClient`, which tests replace with a fake.
- Tests never touch the real `data/` or `data_demo/`: use `tmp_path` (and `X-Data-Dir` for routes).
- Every router prefix is listed in `web/packages/frontend/vite.config.ts` (`tests/test_frontend_proxy.py`).
- Client path segments go through `seg()` in `api.ts`.
- Baseline: 3 failing tests in `tests/test_database.py`. `test_init_assets_has_correct_columns` is fixed in Task 2;
  the other two stay.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **An existing asset saved by a path that doesn't know about identifiers keeps them.** These paths are CSV import
   without the columns, Streamlit's security-master editor writing a frame without them, `add_asset` from trades,
   the research agent and the positions tab. → Task 2 tests.
2. **Streamlit sees no EDGAR rows.** A fund with a CSV snapshot from May and an EDGAR snapshot from September still
   returns the May rows from `get_fund_holdings(t)`. → Task 4 test.
3. **One fund failing doesn't stop the rest.** The spike hit a 504 for VGIT. That fund is recorded as `error` with
   its message, the others are stored, and the next run retries it. → Task 5 test.
4. **Refreshing again writes nothing.** An unchanged filing adds no duplicate rows. The backfill never overwrites a
   user-entered ISIN and never gives an asset an ISIN another asset already has. → Task 5 tests.
5. **Refresh without `EDGAR_IDENTITY` gives a readable 400 and writes nothing.** The Fund holdings screen says how to
   set it. → Task 6 test, Task 8 browser check.

---

### Task 1: Identifier validation

**Files:**
- Create: `src/identifiers.py`, `tests/test_identifiers.py`

**Interfaces:**
- Produces:
  - `normalise_cusip(value: str) -> str`
  - `normalise_isin(value: str) -> str`
  - `normalise_edgar_id(value: str) -> str`
  - `isin_country(isin: str) -> str`
  - `clean_identifier(value: object) -> str | None`
  - `isin_check_digit(body11: str) -> str`: the Luhn digit for an 11-character ISIN body, used by `normalise_isin`
    and the demo seed
  - The three `normalise_*` functions strip and upper-case their input and raise `ValueError` with a readable message.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("raw,expected", [("037833100", "037833100"), (" 67066g104 ", "67066G104")])
def test_cusip_accepts_and_upper_cases(raw, expected): assert normalise_cusip(raw) == expected

@pytest.mark.parametrize("raw,phrase", [("037833101", "check digit"), ("03783310", "9 characters"), ("03783310!", "9 characters")])
def test_cusip_refuses(raw, phrase):
    with pytest.raises(ValueError, match=phrase): normalise_cusip(raw)

@pytest.mark.parametrize("raw,expected", [("us0378331005", "US0378331005"), ("GB0031348658", "GB0031348658"), ("US67066G1040", "US67066G1040")])
def test_isin_accepts(raw, expected): assert normalise_isin(raw) == expected

@pytest.mark.parametrize("raw,phrase", [("US0378331006", "check digit"), ("US03783310", "12 characters"), ("1S0378331005", "12 characters")])
def test_isin_refuses(raw, phrase):
    with pytest.raises(ValueError, match=phrase): normalise_isin(raw)

def test_edgar_id_series_and_cik():
    assert normalise_edgar_id("s000002848") == "S000002848"
    assert normalise_edgar_id("36405") == "0000036405"
    with pytest.raises(ValueError, match="series id"): normalise_edgar_id("S12")

def test_isin_country(): assert isin_country("GB0031348658") == "GB"

def test_isin_check_digit(): assert isin_check_digit("US037833100") == "5"

@pytest.mark.parametrize("raw", [None, "", " ", "N/A", "nan", "None", "<NA>", "000000000", float("nan")])
def test_clean_identifier_placeholders_are_none(raw): assert clean_identifier(raw) is None

def test_clean_identifier_keeps_values(): assert clean_identifier(" US0378331005 ") == "US0378331005"
```

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_identifiers.py -q` — Expected: FAIL (module
  missing).
- [ ] **Step 3: Implement** `src/identifiers.py`.
  - **CUSIP:** 9 characters `[0-9A-Z*@#]`, using the standard modulus-10 "double-add-double" check digit. Letters
    count A=10…Z=35, with `*`=36, `@`=37, `#`=38, and every second character is doubled.
  - **ISIN:** `^[A-Z]{2}[A-Z0-9]{9}[0-9]$`. Convert letters to numbers (A=10…) and run Luhn over the digit string.
  - **EDGAR id:** `^S\d{9}$` (series), or 1–10 digits zero-padded to 10 (CIK). Anything else gives
    `"…is not an EDGAR series id (S followed by 9 digits) or CIK (up to 10 digits)"`.
  - **Messages** name the value, e.g. `"CUSIP 037833101 has a wrong check digit"` and
    `"ISIN must be 12 characters: 2 letters, 9 letters or digits, 1 check digit"`.
  - **Placeholders** for `clean_identifier`, compared upper-case after stripping: `""`, `N/A`, `NAN`, `NONE`,
    `<NA>`, `000000000`. A float NaN also counts as a placeholder.
- [ ] **Step 4: Run** the same command — Expected: PASS.
- [ ] **Step 5: Commit** `feat: CUSIP, ISIN and EDGAR id validation`.

### Task 2: Identifiers in the security master

**Files:**
- Modify:
  - `src/models.py` (`Asset`)
  - `src/database/database.py`: `_init_store` assets columns, `add_asset`, `get_asset`, `get_all_assets`,
    `update_assets_direct`
  - `src/services/schemas/asset.py`, `src/services/assets.py`
  - `tests/test_database.py:42-45`
- Test: `tests/test_database.py`, `tests/services/test_assets.py`, `tests/api/test_assets_route.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `Asset` gains `cusip: Optional[str] = None`, `isin: Optional[str] = None` and `edgar_id: Optional[str] = None`,
    appended after `constituents`.
  - The assets table gains columns `cusip`, `isin` and `edgar_id`, nullable, with the migration default `None`.
  - `AssetRow` gains `cusip: str | None`, `isin: str | None` and `edgar_id: str | None`.
  - `CreateAssetRequest` gains the same three fields as optional.
  - `UpdateAssetRequest` gains the same three fields. Here `""` clears the field, so the "cannot be null" rule stays
    as it is for every other field.

- [ ] **Step 1: Write the failing tests**
  - `test_database.py`:
    - `test_init_assets_has_correct_columns` asserts the full list:
      `["ticker","name","asset_type","currency","sector","income_rate","payment_frequency","cusip","isin","edgar_id"]`.
    - `test_add_asset_without_identifiers_keeps_stored_ones`: add AAPL with an ISIN, then
      `add_asset(Asset("AAPL", STOCK, "Apple"))`. The ISIN and CUSIP are still stored.
    - `test_update_assets_direct_keeps_identifier_columns_missing_from_frame`: write a frame without
      `cusip`/`isin`/`edgar_id` columns. The stored values survive.
    - `test_get_asset_reads_identifiers`.
  - `test_assets.py`:
    - create with `cusip="037833100", isin="us0378331005"` stores them upper-cased;
    - update with `isin=""` clears it;
    - a bad check digit is a `ValueError` matching `"check digit"`;
    - a second asset with the same ISIN raises matching `"already exists"`;
    - `edgar_id` on a Stock raises matching `"only for ETF and Fund"`;
    - `edgar_id="s000002848"` on an ETF is stored as `S000002848`.
  - `test_assets_route.py`: the create response includes `"cusip": None, "isin": None, "edgar_id": None` (update the
    existing `test_create_returns_201_and_the_row` dict), a duplicate ISIN is a 409, a bad ISIN is a 422 or 400 with
    `"check digit"` in the body.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_database.py tests/services/test_assets.py tests/api/test_assets_route.py -q`
  — Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - **`add_asset`:** an `Asset` field left at `None` keeps the stored value for that ticker. This is what protects
    the callers in review focus 1.
  - **`update_assets_direct`:** identifier columns absent from the passed frame are merged back from the stored
    frame by ticker.
  - **`get_all_assets`:** returns the three columns with `None` for missing values, never `""` or NaN.
  - **Schemas:** validate through `normalise_*` in `field_validator`s, with `""` passing through as "clear".
  - **`services/assets`:**
    - ISIN uniqueness (case-folded) against other tickers: `"ISIN US0378331005 already exists on AAPL."`.
    - `edgar_id` only when the resulting type is ETF or Fund: `"edgar_id is only for ETF and Fund assets."`.
    - `_to_row` maps the new fields.
- [ ] **Step 4: Run** the same command — Expected: PASS. Then run the full suite: only the 2 baseline failures
  remain.
- [ ] **Step 5: Commit** `feat: CUSIP, ISIN and EDGAR id on the security master`.

### Task 3: CSV import accepts CUSIP and ISIN

**Files:**
- Modify: `src/services/portfolios.py` (`_parse_csv`, missing-columns message), `src/data/ingestion.py`
  (`load_portfolio_from_frame`)
- Test: `tests/services/test_csv_import.py`

**Interfaces:**
- Consumes: Task 1, Task 2 (`Asset.cusip`/`isin`).

- [ ] **Step 1: Write the failing tests**
  - `test_csv_import_stores_cusip_and_isin`: columns `CUSIP,ISIN` with `037833100,us0378331005`. The asset is
    stored with `US0378331005`.
  - `test_csv_import_blank_identifier_keeps_stored`: AAPL is stored with an ISIN, and re-importing with a blank ISIN
    keeps it.
  - `test_csv_import_without_identifier_columns_keeps_stored`.
  - `test_csv_import_bad_isin_is_row_numbered_and_writes_nothing`: the message contains `"row 3: ISIN"`, and the
    portfolio and asset counts are unchanged.
  - `test_csv_import_isin_twice_in_file_is_refused`: two tickers in one file with the same ISIN.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_csv_import.py -q` — Expected: new tests
  FAIL.
- [ ] **Step 3: Implement.**
  - Validate each non-blank `CUSIP`/`ISIN` cell with `normalise_*`, adding `row {n}: ISIN …` problems.
  - In `load_portfolio_from_frame`, use `cell(row, "ISIN")` and fall back to the stored value when it's blank, as
    Sector does. Pass `edgar_id` through from the stored asset.
  - The missing-columns message lists CUSIP and ISIN among the optional columns.
- [ ] **Step 4: Run** the same command — Expected: PASS.
- [ ] **Step 5: Commit** `feat: CSV import takes CUSIP and ISIN columns`.

### Task 4: Fund holdings storage with a source

**Files:**
- Modify: `src/database/database.py` (fund holdings section, `_init_store`, `_MIGRATION_DEFAULTS`)
- Test: `tests/test_database.py`

**Interfaces:**
- Produces:
  - **`FUND_HOLDINGS_COLUMNS`** (module constant):
    `["fund_ticker","as_of_date","holding_ticker","holding_name","weight","sector","asset_type","cusip","isin","lei","value_usd","asset_category","issuer_category","country","currency","payoff","is_derivative","maturity_date","coupon","source","filing_id"]`
  - **Migration:** existing rows get `source="csv"`. Other new columns default to `None`.
  - **`save_fund_holdings(fund_ticker, as_of_date, holdings, source="csv", filing_id=None) -> None`** replaces the
    same `(fund_ticker, as_of_date, source)`. Columns missing from `holdings` are filled with `None`.
  - **`get_fund_holdings(fund_ticker, as_of_date=None, sources=("csv",)) -> DataFrame`**
  - **`list_fund_holdings_dates(fund_ticker, sources=("csv",)) -> list[str]`**
  - **`delete_fund_holdings(fund_ticker, as_of_date, source="csv") -> None`**
  - **`list_funds_with_holdings(sources=("csv",)) -> list[str]`**
  - **`list_fund_holdings_snapshots() -> DataFrame`** returns one row per `(fund_ticker, as_of_date, source)`, with
    columns `fund_ticker, as_of_date, source, filing_id, holdings` (row count), all sources included.
  - **`record_holdings_refresh(fund_ticker, status, message="", filing_id=None) -> None`** upserts one row per fund
    in a new `fund_holdings_refresh.parquet`, with columns `fund_ticker, last_tried_at, status, message, filing_id`.
    Status is one of `ok | unchanged | not_found | error`.
  - **`get_holdings_refresh() -> DataFrame`**

- [ ] **Step 1: Write the failing tests**
  - `test_fund_holdings_migration_marks_old_rows_csv`: write a 7-column file by hand, construct `Database`, and
    every row has `source == "csv"`.
  - `test_get_fund_holdings_defaults_to_csv_only`: a CSV snapshot `2026-05-13` and an EDGAR snapshot `2026-09-30`.
    `get_fund_holdings("VTI")` returns the May rows, and `sources=("csv","edgar")` returns September.
  - `test_save_same_date_other_source_keeps_both`.
  - `test_delete_defaults_to_csv`: deleting `2026-09-30` without a source leaves the EDGAR snapshot.
  - `test_list_fund_holdings_snapshots_counts_rows`.
  - `test_record_holdings_refresh_upserts`.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_database.py -q -k "fund_holdings or holdings_refresh"`
  — Expected: FAIL.
- [ ] **Step 3: Implement** as per Interfaces. Default `sources=("csv",)` everywhere existing callers reach.
- [ ] **Step 4: Run** the same command, then `uv run --extra dev python -m pytest tests -q -k "lookthrough or fund"` —
  Expected: PASS.
- [ ] **Step 5: Commit** `feat: fund holdings snapshots carry a source; old readers see CSV only`.

### Task 5: EDGAR adapter, refresh, backfill, weekly job

**Files:**
- Create: `src/data/edgar.py`, `src/data/fund_holdings_refresh.py`, `tests/test_edgar.py`,
  `tests/test_fund_holdings_refresh.py`, `.env.example`
- Modify: `pyproject.toml` (add `edgartools` to `dependencies`), `src/production.py` (job), `uv.lock`
- Test: `tests/services/test_production.py` (job is registered)

**Interfaces:**
- Consumes: Tasks 1, 2, 4.
- Produces (`src/data/edgar.py`):
  - **`edgar_identity() -> str`** returns `os.environ["EDGAR_IDENTITY"]` stripped. When that's missing or blank it
    raises `ValueError("EDGAR_IDENTITY is not set. Add a line EDGAR_IDENTITY=\"Your Name you@example.com\" to .env and restart the API.")`.
  - **`@dataclass NportSnapshot`** with `as_of_date: str` (ISO, the reporting period), `filing_id: str`,
    `series_id: str` and `holdings: pd.DataFrame` (the `FUND_HOLDINGS_COLUMNS` minus `fund_ticker`, `as_of_date`,
    `source` and `filing_id`).
  - **`nport_to_holdings(raw: pd.DataFrame) -> pd.DataFrame`** maps edgartools' `investment_data()` columns:
    - `name→holding_name`, `ticker→holding_ticker` (upper-cased), `cusip`, `isin`, `lei`
    - `value_usd`, and `pct_value/100→weight`
    - `asset_category` (also copied to `asset_type`), `issuer_category`
    - `investment_country→country`, `currency_code→currency`, `payoff_profile→payoff`, `is_derivative`
    - `maturity_date` (ISO string or None), and `annualized_rate→coupon` (float or None)
    - `sector=""`
    - Every identifier goes through `clean_identifier`. Rows are kept as they are; weights are not rescaled here.
  - **`class EdgarClient`**:
    - `__init__(self, identity: str | None = None)` calls `edgar.set_identity(identity or edgar_identity())`.
    - `fetch_latest(self, ticker: str, edgar_id: str | None = None) -> NportSnapshot | None` uses
      `Fund(edgar_id or ticker).get_latest_report()`.
    - The filing id is `report.filing.accession_no`, the series id is `report.series_id`, and the date is
      `report.reporting_period`.
    - It returns `None` when edgartools raises `CompanyNotFoundError` or returns no report. Other errors propagate.
- Produces (`src/data/fund_holdings_refresh.py`):
  - **`held_funds(db) -> list[str]`** returns ETF and Fund tickers with a position in any portfolio, sorted.
  - **`refresh_fund_holdings(db, client, tickers: list[str] | None = None) -> dict`** returns keys `refreshed`,
    `unchanged`, `not_found`, `failed` (`"T: message"`), `inner` and `backfill`:
    - `tickers=None` means `held_funds(db)`.
    - Per fund it calls `client.fetch_latest(t, asset.edgar_id)`.
    - `None` is recorded as `not_found`. An exception is caught, recorded as `error` with `str(exc)`, and the loop
      continues.
    - A `filing_id` already stored for that fund is recorded as `unchanged` and nothing is written.
    - Otherwise it saves with `source="edgar"` and records `ok`.
    - **Inner funds:** for rows with `issuer_category == "RF"`, `asset_category != "STIV"`, `weight >= 0.01` and a
      ticker, it fetches and stores those funds too, under their own ticker. That's at most 2 levels below a held
      fund, with a visited set. A failure here is reported in `inner` but not recorded as the held fund's error.
    - It ends with `backfill = backfill_identifiers(db)`.
  - **`backfill_identifiers(db) -> dict`** returns `{"filled": [tickers], "ambiguous": {ticker: [isins]}}`:
    - It only considers Stock assets with no ISIN.
    - It looks at equity rows (`asset_category in {"EC","EP"}`) of every fund's newest snapshot, all sources, whose
      `holding_ticker` equals the asset's ticker.
    - Exactly one distinct ISIN, held by no other asset, sets `isin`, and also `cusip` if that's empty. Anything
      else is ambiguous.
  - **`ambiguous_identifiers(db) -> dict[str, list[str]]`** gives the same rule's ambiguous part, read-only.
- Produces (`src/production.py`): **`JOB_REGISTRY["refresh_fund_holdings"]`** runs every `60 * 24 * 7` minutes
  (weekly), with the description `"Fetch the latest SEC N-PORT holdings for held ETFs and funds."`. The callable is
  `refresh_fund_holdings(db, EdgarClient())`.

- [ ] **Step 1: Write the failing tests**
  - `test_edgar.py`:
    - `nport_to_holdings` on a 4-row frame built in the test with edgartools' column names: an equity with ticker,
      an international equity with `ticker=None`, a bond with maturity and rate, and an `N/A` CUSIP.
    - It asserts weights `0.0714…` from `pct_value 7.14`, None placeholders, `country`, `coupon` and
      `asset_type == asset_category`.
    - `edgar_identity` raises matching `"EDGAR_IDENTITY is not set"` under `monkeypatch.delenv`.
  - `test_fund_holdings_refresh.py`, with a `FakeClient` returning canned `NportSnapshot`s per ticker, raising for
    `"VGIT"` and returning None for `"BASMX"`:
    - **refresh stores and records:** VTI `ok`, VGIT `error` with its message, BASMX `not_found`, and VTI rows
      present with `source == "edgar"`.
    - **re-run is unchanged:** the same filing gives `unchanged`, and the row count is the same after the second run.
    - **edgar_id is passed:** BASMX with `edgar_id="S000012345"` reaches the fake with that id.
    - **inner fund fetched once:** fund A holds fund B (RF, EC, 10%), and B holds A, so the cycle stops. B is stored.
    - **backfill:** fills AAPL's ISIN from VTI and VOO rows that agree. It's ambiguous when two funds give AAPL
      different ISINs. It never overwrites an existing ISIN. It skips an ISIN already on another asset.
  - `tests/services/test_production.py`: `"refresh_fund_holdings" in JOB_REGISTRY` with a weekly interval.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_edgar.py tests/test_fund_holdings_refresh.py tests/services/test_production.py -q`
  — Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Add the dependency with `uv add edgartools`.
  - Write `.env.example` with placeholder lines `ANTHROPIC_API_KEY=` and
    `EDGAR_IDENTITY="Your Name you@example.com"`, plus a one-line comment that the SEC asks automated clients for a
    name and email.
  - **Locally only, not committed:** append `EDGAR_IDENTITY="…"` with the user's value to `.env`. The controller
    does this; it's in the conversation, not the plan.
- [ ] **Step 4: Run** the same command — Expected: PASS. Then run `git grep -n passmail` — Expected: no output.
- [ ] **Step 5: Commit** `feat: fetch fund holdings from SEC N-PORT, backfill ISINs, weekly job`.

### Task 6: Fund holdings service and `/fund-holdings` routes

**Files:**
- Create: `src/services/fund_holdings.py`, `src/services/schemas/fund_holdings.py`,
  `src/api/routers/fund_holdings.py`, `tests/services/test_fund_holdings.py`, `tests/api/test_fund_holdings_route.py`
- Modify: `src/api/main.py` (mount), `src/api/rate_limit.py` (`"/fund-holdings/refresh"` in
  `_EXACT_LIMITED_PATHS`), `web/packages/frontend/vite.config.ts` (`'/fund-holdings'`), `src/services/__init__.py` if
  services are listed there

**Interfaces:**
- Consumes: Tasks 4 and 5.
- **Schemas** (`schemas/fund_holdings.py`):
  - **`FundSnapshotInfo`**: `as_of_date: str`, `source: Literal["csv","edgar"]`, `filing_id: str | None`,
    `holdings: int`.
  - **`FundStatus`**:
    - `ticker`, `name`, `asset_type`, `edgar_id: str | None`
    - `snapshots: list[FundSnapshotInfo]` (newest first)
    - `in_use: FundSnapshotInfo | None`: the newest by `as_of_date`, with CSV winning a tie
    - `last_tried_at: str | None`, `last_status: str | None`, `last_message: str | None`
  - **`AmbiguousIdentifier`**: `ticker: str`, `isins: list[str]`.
  - **`FundHoldingsList`**: `funds: list[FundStatus]`, `ambiguous: list[AmbiguousIdentifier]`, `identity_set: bool`.
  - **`RefreshRequest`**: `tickers: list[Ticker] | None = None`.
  - **`RefreshResult`**: `refreshed`, `unchanged`, `not_found`, `failed`, `filled_identifiers: list[str]`.
  - **`UploadHoldingsRequest`**: `as_of_date: date` (not in the future), `csv_text: str` (min length 1).
  - **`HoldingRow`**: `holding_ticker`, `holding_name`, `weight`, `cusip`, `isin`, `country`, `asset_category`,
    `issuer_category`, `value_usd`, `maturity_date`, `coupon`, `payoff`, `sector`. Every field except
    `holding_name` and `weight` is optional.
  - **`HoldingsPage`**: `fund_ticker`, `as_of_date`, `source`, `total: int`, `offset: int`,
    `rows: list[HoldingRow]`.
- **Service functions:**
  - **`list_funds(data_dir) -> FundHoldingsList`** returns the held funds (via `held_funds`) plus any other fund that
    has a snapshot.
  - **`refresh(data_dir, tickers: list[str] | None = None, client=None) -> RefreshResult`**: `client=None` builds an
    `EdgarClient()`, so a missing identity raises the `ValueError` (→ 400). It's also a 400 for a ticker that's not
    an ETF or Fund (`"… is not an ETF or Fund."`), and a 404 for an unknown ticker.
  - **`upload_csv(data_dir, ticker, body) -> FundStatus`** uses `Ingester.parse_fund_holdings_csv` and saves
    `source="csv"`. A parse error is a 400 with the parser's message.
  - **`get_holdings_page(data_dir, ticker, as_of_date=None, source=None, q="", offset=0, limit=100) -> HoldingsPage`**:
    - With no date it serves the `in_use` snapshot.
    - `q` matches ticker, name or ISIN, case-insensitively.
    - Rows are sorted by weight, descending. `limit` is at most 500.
    - With no snapshot it raises `ValueError("Holdings for VTI do not exist.")`, which maps to a 404.
  - **`delete_snapshot(data_dir, ticker, as_of_date, source) -> None`**: a 404 when that snapshot doesn't exist.
- **Routes** (prefix `/fund-holdings`):
  - `GET ""`
  - `POST /refresh` with a `RefreshRequest` JSON body
  - `POST /{ticker}/csv` (201)
  - `GET /{ticker}/holdings?as_of=&source=&q=&offset=&limit=`
  - `DELETE /{ticker}/snapshots/{as_of}?source=` (required; 204)

- [ ] **Step 1: Write the failing tests**
  - **Service**, with a fake client passed in:
    - `list_funds` shows held funds with no snapshot as `in_use=None`.
    - `in_use` picks a newer CSV over an older EDGAR snapshot, and CSV on a tie.
    - The `refresh` result fields.
    - An identity-less `refresh` raises matching `"EDGAR_IDENTITY is not set"` and writes nothing.
    - `upload_csv` with an iShares-style text from the `parse_fund_holdings_csv` tests, and a future date is refused.
    - Paging and search: `total` is the full count, `rows` the slice, and `q="appl"` finds AAPL.
    - Deleting a missing snapshot raises matching `"does not exist"`.
  - **Routes:**
    - `GET` 200 shape.
    - `POST /fund-holdings/refresh` with no body is a 422, and with `{}` it calls the service. Monkeypatch
      `EdgarClient` in `src.services.fund_holdings` to the fake.
    - Without `EDGAR_IDENTITY` (delenv) it's a 400 whose body contains `"EDGAR_IDENTITY"`.
    - CSV upload 201, holdings page 200, delete 204, then 404.
    - `/fund-holdings/refresh` is rate-limited, as the existing tests in `tests/api/test_rate_limit.py` assert for
      `/demo/reset`.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_fund_holdings.py tests/api/test_fund_holdings_route.py tests/test_frontend_proxy.py tests/api/test_rate_limit.py -q`
  — Expected: FAIL.
- [ ] **Step 3: Implement** as per Interfaces.
- [ ] **Step 4: Run** the same command — Expected: PASS.
- [ ] **Step 5: Commit** `feat: /fund-holdings list, refresh, CSV upload, holdings page, delete`.

### Task 7: Demo funds get holdings

**Files:**
- Modify: `src/demo.py` (`seed`)
- Test: `tests/services/test_demo.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 4.

- [ ] **Step 1: Write the failing test**
  - `test_seed_writes_demo_holdings` checks that after `seed(tmp, with_prices=False)`:
    - each of DMND, FRTS, EMRD and GRNT has a `source="csv"` snapshot dated 60 days before today;
    - DMND and FRTS hold ACME, BDRK and CRST plus two names not in the security master, one with an ISIN and no
      ticker;
    - EMRD and GRNT hold only `asset_category="DBT"` rows with a maturity and coupon;
    - every weight list sums to 1.0 ± 0.001;
    - ACME, BDRK and CRST have ISINs that `normalise_isin` accepts, and those ISINs appear on their fund rows.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_demo.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Use made-up ISINs with prefix `XS` and computed check digits. Write a small helper in `demo.py` that appends the
    check digit using the same Luhn function, exposed from `src/identifiers.py` as `isin_check_digit(body11: str) -> str`.
  - Demo reset keeps working because it reseeds.
- [ ] **Step 4: Run** the same command plus `tests/api/test_demo.py` — Expected: PASS.
- [ ] **Step 5: Commit** `feat: demo funds carry holdings snapshots`.

### Task 8: Security master identifiers and the Fund holdings screen

**Files:**
- Create: `web/packages/frontend/src/views/FundHoldings.tsx`
- Modify:
  - `web/packages/frontend/src/api.ts`
  - `web/packages/frontend/src/views/SecurityMaster.tsx`
  - `web/packages/frontend/src/App.tsx`: view `'funds'`, label "Fund holdings", after `'securities'`, with an icon
    and title
  - `web/CLAUDE.md` (Screens)

**Interfaces:**
- Consumes: Task 2 (`AssetRow` fields) and Task 6 routes.
- `api.ts`:
  - `AssetRow`, `UpdateAssetBody` and the create body gain `cusip`, `isin` and `edgar_id`.
  - New functions: `fetchFundHoldings(dataDir)`, `refreshFundHoldings(tickers: string[] | null, dataDir)`,
    `uploadFundHoldingsCsv(ticker, asOf, csvText, dataDir)`,
    `fetchFundHoldingsPage(ticker, {asOf?, source?, q?, offset?, limit?}, dataDir)` and
    `deleteFundHoldingsSnapshot(ticker, asOf, source, dataDir)`.
  - Every path segment goes through `seg()`.

- [ ] **Step 1: Implement the Security master changes.**
  - Add CUSIP and ISIN columns as in-row inputs, upper-cased as you type.
  - Add an EDGAR id input, shown only when the row's type is ETF or Fund (otherwise "—").
  - Add the same fields in "Add an asset".
  - `changes()` sends a cleared field as `""`.
  - Client-side length checks (CUSIP 9, ISIN 12). The server stays the authority for check digits, and its message
    is shown in the row.
- [ ] **Step 2: Implement the Fund holdings screen.**
  - **When `identity_set` is false**, show a card above everything: "Fetching from EDGAR needs `EDGAR_IDENTITY` in
    `.env` (your name and email; the SEC asks automated clients for one). Restart the API after adding it." Refresh
    stays disabled.
  - **The table of funds:**
    - columns: ticker, name, source and as-of of `in_use` ("—" when none), holdings, last refresh (time and status),
      last message
    - a *Refresh* button per row, and *Refresh all* above the table. Buttons are disabled while a request is in
      flight, and a double-click sends one request.
    - The refresh result is summarised as "3 updated, 24 unchanged, 1 not on EDGAR, 1 failed", with the failures
      listed.
  - **Opening a fund** (click its row) shows a panel with:
    - **Snapshots:** each with source and date, and *Delete* that needs a second click.
    - **Holdings:** paged, 100 per page, searchable, with columns ticker, name, ISIN, country, category, weight
      (3 decimals %), value and maturity/coupon for debt.
    - ***Upload vendor CSV:*** a file input, an as-of date (default today, no future dates), and the format help
      from Streamlit's expander (`src/app.py:3459-3472`) as a details element.
    - A not-found fund shows "Not found on EDGAR. If it's a registered fund, set its EDGAR series id on the Security
      master."
  - **Under the table:** the ambiguous identifiers, as "AAPL: two ISINs in fund holdings (…, …), set it on the
    Security master".
  - **States:** error (with the start-the-API hint only when `status === 0`), a loading skeleton, and loaded. It's
    mounted per dataset (`key={dataDir}`), like Security master.
- [ ] **Step 3: Verify** `cd web && npm run build && npm run typecheck && npm run lint` — Expected: exit 0. Record any
  new `set-state-in-effect` warnings of the existing pattern in the ledger.
- [ ] **Step 4: Commit** `feat: Fund holdings screen; identifiers on the Security master`.

### Task 9: Live check, browser check and docs

- [ ] **Step 1: Live fetch** against a scratch copy of `data/`, using the API started from a temp working directory
  as in earlier plans, with `EDGAR_IDENTITY` set. Call `POST /fund-holdings/refresh {}`. Expected:
  - VTI, VOO, VCIT and the rest `refreshed` with as-of dates in Aug–Oct 2026;
  - GLDM and BASMX `not_found`;
  - `filled_identifiers` non-empty (BLK, PRU and other direct stocks inside VTI);
  - a second call reports all `unchanged`.

  Checksum `data/` and `data_demo/` before and after; they must be unchanged.
- [ ] **Step 2: Browser check** in headless Chromium against scratch copies (the demo for 1–6, the live copy from
  Step 1 for 7–9):
  1. Security master: set an ISIN with a bad check digit and see the server's message; a good one saves; clearing it
     saves.
  2. EDGAR id appears only for ETF and Fund rows.
  3. Fund holdings under Demo lists DMND, EMRD, FRTS and GRNT with `csv` snapshots. Opening DMND shows ACME and the
     ISIN-only row.
  4. Upload a vendor CSV for EMRD dated today. It becomes `in_use`, and deleting it (second click) returns to the
     seeded snapshot.
  5. With the API started without `EDGAR_IDENTITY`, the identity card shows and Refresh is disabled.
  6. Unreachable API: the error card. No overflow at 400 px, and no page errors.
  7. Live copy: Refresh all shows the summary line. VTI's holdings page shows 3,534 total, and searching "nvidia"
     finds NVDA.
  8. A double-click on Refresh sends one request.
  9. The ambiguous list renders (or is absent when empty).
- [ ] **Step 3: Docs.**
  - `docs/superpowers/parity/checklist.md`: Look-through row → "partial (plan 2h-a): holdings from EDGAR N-PORT
    and vendor CSV on the Fund holdings screen; profiles refresh by job only (no manual fetch, view or delete:
    behaviour change); look-through on Exposure and Risk in plan 2h-c". Add a "Verified in plan 2h-a" section with
    the checks above.
  - `src/api/CLAUDE.md` gets the `/fund-holdings` row. `src/services/CLAUDE.md` gets the layout line for
    `fund_holdings.py`.
  - `README.md` gets a line on `EDGAR_IDENTITY` where `.env` is described.
- [ ] **Step 4: Full suite** `uv run --extra dev python -m pytest -q` — Expected: only the 2 remaining baseline
  failures.
- [ ] **Step 5: Commit** `docs: fund holdings and identifiers (plan 2h-a)`.
