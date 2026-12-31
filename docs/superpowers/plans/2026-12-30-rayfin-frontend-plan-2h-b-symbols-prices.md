# Underlying Symbols and Prices Implementation Plan (plan 2h-b)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every equity held inside a fund gets an exchange symbol (from its holdings row, from OpenFIGI, or set by
hand), and a daily price history in its trading currency with the FX histories to convert it to USD. Fund holdings
shows how much of each fund is priced.

This is the second of three plans for the look-through spec. Plan 2h-a (PR #20) added identifiers, EDGAR holdings and
the Fund holdings screen. Plan 2h-c adds the look-through model, the switch, Exposure and Risk, and reads what this
plan stores.

**Architecture:**
- A new **underlyings** table holds one row per distinct underlying security, built from the stored holdings
  snapshots. A sync step needs no network.
- `src/data/symbols.py` is pure logic: the exchange table, ticker normalisation and choosing a listing among
  OpenFIGI's results.
- `src/data/openfigi.py` and `src/data/underlying_prices.py` put OpenFIGI and yfinance behind small adapters, so
  tests use fakes.
- Mapping and price collection are resumable. They write progress after every request or batch, take a cross-process
  lock, have a time budget, and run from a daily production job. A CLI command does the long first fill.
- **Prices are stored in one long parquet** (`underlying_prices.parquet`: `symbol`, `date`, `close`), in the
  symbol's own currency. FX pairs (`JPYUSD=X`) live in the same file.
  - An underlying that is also a directly held asset keeps using `data/prices/<TICKER>.parquet` and is never
    downloaded twice.
  - Plan 2h-c turns prices into USD returns.

**Tech Stack:** Python 3.12, pandas, requests (OpenFIGI), yfinance 1.2, FastAPI, pydantic; React 19 + TypeScript.

**Spec:** `docs/superpowers/specs/2026-12-30-look-through-design.md`. This plan covers these sections: "Underlying
securities and their symbols", "Underlying prices", "Jobs" (`collect_underlying_prices`, and mapping in the holdings
job), "Currency" (FX histories and a currency per symbol), "Screens" → Fund holdings "% priced", and the constraint
"Before underlying prices exist… N of M underlyings priced" (the counts only).

**Calls made in this plan (beyond the spec):**
- **Symbol sources.** The spec names `nport`, `openfigi`, `manual` and `none`. This plan uses `holding` in place
  of `nport`, because CSV rows supply tickers too. It adds `direct` (the symbol is a held asset's own price file) and
  `pending` (waiting for OpenFIGI).
- **Price conversion is left to 2h-c.** Prices are stored in the symbol's own currency and converted through returns
  in 2h-c, so London's pence-vs-pounds quoting doesn't matter.
- **Glitch masking is left to 2h-c.** `risk._daily_returns`' round-trip masking is applied in 2h-c, when returns are
  built.
- **Each job run has a 30-minute budget.** The first fill also has a CLI command, because `POST
  /production/jobs/{name}/run` is synchronous.

**Branch:** `feature/look-through-2h-b`, created from `feature/look-through` (PR #20 is not merged yet). Rebase it
onto `main` once PR #20 merges.

## Global Constraints

- **Service layer:** no `fastapi`/`click`/`streamlit` imports. `ValueError` phrasing follows `src/services/CLAUDE.md`
  ("not found"/"does not exist"/"do not exist" → 404, "already exists" → 409, everything else → 400). Database access
  only via `_get_db`.
- **No network in tests.** OpenFIGI goes through `OpenFigiClient` and yfinance through `YFinancePriceSource`. Tests
  pass fakes.
- **Tests never touch the real `data/` or `data_demo/`.** Use `tmp_path`, and `X-Data-Dir` for routes.
- **Only ISINs and CUSIPs are sent to OpenFIGI.** No names and no portfolio data. The optional key comes from
  `OPENFIGI_API_KEY` in the environment and never appears in a committed file.
- **Every new parquet write goes through `src.database.database._write_parquet_atomic`.**
- **Priced** means the underlying has a symbol and at least **30** stored closes, the same minimum as
  `services/risk._daily_returns`. The constant is `MIN_PRICES = 30` in `src/data/underlyings.py`.
- **Streamlit is untouched.** Nothing in this plan changes what `src/app.py` reads.
- **Client and proxy:** client path segments go through `seg()` in `api.ts`. No new router prefix; everything is under
  `/fund-holdings`.
- **Baseline:** the full suite has 845 passed and 2 failed (`tests/test_database.py::test_get_historical_prices_*`).
  The 2 failures are pre-existing; leave them.
- **Commits** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Interrupting the first fill and running it again loses nothing and repeats nothing.** Mapping and price
   collection persist after each OpenFIGI request or price batch. A killed run leaves readable files, and the next
   run starts with what is still pending. → Task 3 and Task 4 tests.
2. **A rate limit stops the run cleanly.** OpenFIGI 429 or yfinance "Rate limited" saves progress, marks nothing as
   failed, and reports `rate_limited`. The next run continues. → Task 3 and Task 4 tests.
3. **A non-US ticker is never used as a US symbol.** An international row with ticker `7203` and a JP ISIN goes to
   OpenFIGI and becomes `7203.T`, not `7203`. → Task 1 and Task 2 tests.
4. **A manual symbol survives everything automatic.** A re-sync, a re-map and a refresh of holdings keep it. Clearing
   it puts the row back to automatic. → Task 2 and Task 6 tests.
5. **A symbol that is also a direct holding is never downloaded into the underlying store.** BABA held directly and
   in a fund uses `data/prices/BABA.parquet`. → Task 2 and Task 4 tests.

---

### Task 1: Exchange table and symbol rules

**Files:**
- Create: `src/data/symbols.py`, `tests/test_symbols.py`

**Interfaces:**
- Produces (`src/data/symbols.py`, pure, no I/O):
  - **`EXCHANGES: dict[str, tuple[str, str]]`** maps an OpenFIGI `exchCode` to a yfinance suffix and an ISO
    currency. This is the starting table; Task 9's live check may add rows.

    | exchCode | suffix | currency | | exchCode | suffix | currency |
    |---|---|---|---|---|---|---|
    | US, UN, UW, UQ, UA, UR, UP | `""` | USD | | KS | `.KS` | KRW |
    | LN | `.L` | GBP | | KQ | `.KQ` | KRW |
    | JP, JT | `.T` | JPY | | TT | `.TW` | TWD |
    | HK | `.HK` | HKD | | CG | `.SS` | CNY |
    | SW, SE, VX | `.SW` | CHF | | CS | `.SZ` | CNY |
    | GY, GR | `.DE` | EUR | | CH | by code (see below) | CNY |
    | FP | `.PA` | EUR | | IN, IS | `.NS` | INR |
    | NA | `.AS` | EUR | | IB | `.BO` | INR |
    | BB | `.BR` | EUR | | IJ | `.JK` | IDR |
    | ID | `.IR` | EUR | | MK | `.KL` | MYR |
    | IM | `.MI` | EUR | | TB | `.BK` | THB |
    | SM | `.MC` | EUR | | PM | `.PS` | PHP |
    | PL | `.LS` | EUR | | BZ | `.SA` | BRL |
    | AV | `.VI` | EUR | | MM | `.MX` | MXN |
    | FH | `.HE` | EUR | | CI | `.SN` | CLP |
    | DC | `.CO` | DKK | | SJ | `.JO` | ZAR |
    | SS | `.ST` | SEK | | IT | `.TA` | ILS |
    | NO | `.OL` | NOK | | TI | `.IS` | TRY |
    | CN, CT | `.TO` | CAD | | AB | `.SR` | SAR |
    | AU | `.AX` | AUD | | QD | `.QA` | QAR |
    | NZ | `.NZ` | NZD | | PW | `.WA` | PLN |
    | SP | `.SI` | SGD | | GA | `.AT` | EUR |
    | HB | `.BD` | HUF | | CK | `.PR` | CZK |

  - **`PRIMARY_BY_COUNTRY: dict[str, list[str]]`** gives each ISIN country prefix its home exchange codes, best first.
    Examples: `"JP": ["JP","JT"]`, `"GB": ["LN"]`, `"CH": ["SW","SE","VX"]`, `"HK": ["HK"]`, `"KR": ["KS","KQ"]`,
    `"CN": ["CG","CS","CH","HK"]`, `"DE": ["GY","GR"]`, `"CA": ["CT","CN"]`, `"US": ["US","UN","UW","UQ","UA"]`.
    There is one entry for every country whose exchange is in `EXCHANGES`.
  - **`FALLBACK_ORDER: list[str]`** is used when neither currency nor country decides:
    `["HK","LN","JP","CT","AU","FP","NA","GY","SW","KS","TT","US"]`. Germany's `GR` and `GY` count as home only for
    `DE` ISINs. A `US` listing of a non-US ISIN counts only as the last fallback.
  - **`yf_symbol(exch_code: str, ticker: str) -> str | None`** returns `None` for an exchange that isn't in
    `EXCHANGES`. It normalises the ticker:
    - Trim it and upper-case it.
    - Drop a trailing `/` or `*`, then replace `/`, `.` and spaces with `-`.
    - **HK:** zero-pad numeric codes to 4 digits.
    - **KS/KQ:** zero-pad to 6 digits.
    - **CH:** use `.SS` when the code starts with `6` or `9`, otherwise `.SZ`.
    - Then append the suffix.
    - Examples: `("JP","7203")→"7203.T"`, `("HK","700")→"0700.HK"`, `("LN","BT/A")→"BT-A.L"`,
      `("LN","RR/")→"RR.L"`, `("CT","BBD/B")→"BBD-B.TO"`, `("US","BRK.B")→"BRK-B"`, `("MM","WALMEX*")→"WALMEX.MX"`,
      `("CH","600519")→"600519.SS"`, `("XX","ABC")→None`.
  - **`us_symbol(ticker: str) -> str | None`** handles a ticker taken from a holdings row.
    - It normalises like `yf_symbol(..., "US")`.
    - It returns `None` unless the result matches `^[A-Z]{1,5}(-[A-Z]{1,2})?$`, so tickers like `7203` and `005930`
      never pass.
  - **`currency_of(symbol: str) -> str`** gives the currency from the suffix (via `EXCHANGES`), or `USD` with no
    suffix. FX pairs like `JPYUSD=X` give `USD`.
  - **`choose_listing(rows: list[dict], isin: str | None, holding_currency: str | None) -> dict | None`** chooses among
    OpenFIGI `data` rows.
    - Keep rows with `marketSector == "Equity"` whose `exchCode` is in `EXCHANGES` and whose `yf_symbol` is not
      `None`.
    - Rank by:
      1. The exchange's currency equals `holding_currency`.
      2. The exchange is in `PRIMARY_BY_COUNTRY[isin[:2]]`, earlier in that list first.
      3. Position in `FALLBACK_ORDER`.
      4. `figi == compositeFIGI`.
      5. Shorter ticker.
      6. Ticker, alphabetically.
    - Return the best row, or `None` when nothing is left.
  - **`fx_symbol(currency: str) -> str | None`** returns `f"{currency}USD=X"`, or `None` for USD.

- [ ] **Step 1: Write the failing tests** in `tests/test_symbols.py`.
  - Every `yf_symbol` example above.
  - `us_symbol("BRK.B") == "BRK-B"`. `us_symbol("7203") is None`, `us_symbol("005930") is None`,
    `us_symbol("ABCDEFG") is None`.
  - `currency_of("7203.T") == "JPY"`, `currency_of("AAPL") == "USD"`, `currency_of("JPYUSD=X") == "USD"`.
  - `choose_listing` with the five real cases below. Each fixture lists the rows below plus a few non-home rows
    (`GR`, `E1`, `B3`, and a `US` OTC row):
    - Toyota: `JP3633400001`, JPY. Rows include `JP 7203` (composite), `JT 7203`, `GR TOM`, `US TOYOF`, `LN TYT`.
      Result: `JP 7203`.
    - Nestlé: `CH0038863350`, CHF. Rows include `SW NESN`, `SE NESN`, `GY NESR`, `US NSRGF`. Result: an `SW`/`SE`
      row → `NESN.SW`.
    - Tencent: `KYG875721634`, HKD. Rows include `HK 700`, `HK 80700`, `SW 700`, `US TCTZF`. Result: `HK 700` →
      `0700.HK`.
    - Samsung: `KR7005930003`, KRW. Rows include `KS 005930`. Result: → `005930.KS`.
    - Shell: `GB00BP6MXD84`, GBP. Rows include `LN SHEL`, `GY R6C0`, `US RYDAF`. Result: → `SHEL.L`.
  - With `holding_currency=None`, Tencent still picks HK (it is first in the fallback order). Rows with only `E1`/`B3`
    give `None`.
  - `fx_symbol("JPY") == "JPYUSD=X"`, `fx_symbol("USD") is None`.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_symbols.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `src/data/symbols.py` with the interfaces above.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: exchange table and symbol rules for underlying securities`.

### Task 2: Underlyings table and sync from holdings

**Files:**
- Create: `src/data/underlyings.py`, `tests/test_underlyings.py`
- Modify: `src/database/database.py` (two new tables and their methods), `src/database/CLAUDE.md`
- Test: `tests/test_database.py` (new-table tests)

**Interfaces:**
- Consumes: Task 1, plus `Database.get_fund_holdings(..., sources=...)`, `list_fund_holdings_snapshots()` and
  `get_all_assets()` from plan 2h-a.
- Produces (`src/database/database.py`):
  - **`UNDERLYINGS_FILE = "underlyings.parquet"`** with columns `UNDERLYING_COLUMNS`:
    - Identity: `key`, `isin`, `cusip`, `ticker`, `name`, `country`, `holding_currency`.
    - Symbol: `symbol`, `currency`, `exch_code`, `symbol_source` (`holding`|`openfigi`|`manual`|`direct`|`none`|
      `pending`), `mapped_at` (ISO timestamp or None).
    - Prices: `price_status` (`pending`|`ok`|`no_data`|`direct`|`none`), `first_price_date`, `last_price_date`,
      `price_count` (int), `prices_tried_at`.
  - **`UNDERLYING_PRICES_FILE = "underlying_prices.parquet"`** with columns `symbol`, `date` (datetime64),
    `close` (float).
  - Both files are created empty by `_init_store` and migrate like the other tables.
  - `get_underlyings() -> pd.DataFrame` and `save_underlyings(df) -> None`. Saving is atomic and keeps only
    `UNDERLYING_COLUMNS`, in that order.
  - `get_underlying_prices(symbols: list[str], start: str | None = None) -> pd.DataFrame` returns a **wide** frame:
    `DatetimeIndex` named `date`, one column per requested symbol that has data.
    - It reads the long file with a pyarrow `filters=[("symbol","in",symbols)]`.
    - A symbol that is a directly held asset's ticker with a `data/prices/<T>.parquet` file is read from that file.
  - `upsert_underlying_prices(df_long: pd.DataFrame) -> None` merges on (`symbol`, `date`), keeping the last value,
    and writes atomically.
  - `underlying_price_stats() -> pd.DataFrame` returns one row per symbol in the long file: `symbol`, `first`,
    `last`, `count`.
- Produces (`src/data/underlyings.py`):
  - **`MIN_PRICES = 30`**.
  - **`underlying_key(isin, cusip, ticker) -> str | None`** returns the ISIN, else the CUSIP, else `"TICKER:" + ticker`
    upper-cased, else `None`.
  - **`sync_underlyings(db: Database) -> dict`** returns `{"added": n, "total": n, "direct": n}`. It needs no
    network.
    - **Rows considered:** rows of the newest snapshot of every fund, for each source. A row qualifies when:
      - it is an equity: `asset_category in {"EC","EP"}`, or, for CSV rows with no category,
        `asset_type in {"Stock","ETF"}`;
      - `is_derivative` is not true;
      - `payoff` is not `"Short"`;
      - `weight > 0`.
    - **One row per key.** The first non-empty value wins for each identity column.
    - **Initial symbol for a new key:**
      - A row whose ISIN starts with `US`, or that has no ISIN and `country in (None, "US")`, uses
        `us_symbol(ticker)`, giving `symbol_source="holding"`.
      - Otherwise, with an ISIN or CUSIP, `symbol_source="pending"`, waiting for OpenFIGI.
      - Otherwise `"none"`.
    - **Direct match:** when a key's ISIN equals a direct asset's ISIN, or its symbol equals a direct asset's ticker
      (any type except Cash/CD):
      - `symbol` becomes that ticker, `symbol_source="direct"` and `price_status="direct"`;
      - `price_count` and the price dates come from that asset's price file.
      - Direct matching is re-evaluated on every sync.
    - **Existing rows** keep `symbol`, `symbol_source`, `currency` and the price fields when `symbol_source` is
      `manual`, `openfigi` or `holding`. Only the identity columns are refreshed.
    - Keys that no longer appear in any snapshot are kept, since prices may still be useful.
    - `currency = currency_of(symbol)` whenever a symbol is set. `price_status="pending"` for a new symbol, `"none"`
      without one.
  - **`set_manual_symbol(db, key: str, symbol: str | None) -> dict`** returns the updated row as a dict.
    - It raises `ValueError(f"Underlying '{key}' not found.")` for an unknown key.
    - A symbol is upper-cased and must match `^[A-Z0-9.\-=^]{1,24}$`; otherwise it raises
      `ValueError("Symbol must be 1–24 characters: letters, digits, . - = ^")`.
    - Setting a symbol gives `symbol_source="manual"`, `currency=currency_of(symbol)` and `price_status="pending"`,
      and clears the price fields.
    - `None` resets the row to `symbol_source="pending"` if it has an ISIN or CUSIP, otherwise to the holding rule,
      and clears `symbol` and the price fields.
  - **`coverage(db) -> dict`** returns `{"total", "mapped", "priced"}`, counting keys with a symbol and keys with
    `price_count >= MIN_PRICES`. Direct keys count as priced when their file has enough rows.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_database.py`:
    - the new files are created with their columns;
    - `upsert_underlying_prices` keeps the last value on a duplicate (`symbol`, `date`);
    - `get_underlying_prices` returns wide columns for the requested symbols only and reads a direct ticker from
      `prices/`;
    - `save_underlyings` leaves no `.tmp-` files behind.
  - `tests/test_underlyings.py`, using a `Database(tmp_path)` with two funds' snapshots saved through
    `save_fund_holdings`:
    - **US row from ticker:** `US0378331005` with ticker `AAPL` gives symbol `AAPL`, `holding`.
    - **International row:** `JP3633400001` with ticker `7203` stays `pending` with no symbol (Review Focus 3).
    - **No identifiers, ticker only, country `JP`:** gives `none`.
    - **Same ISIN in two funds:** one row.
    - **Non-equity rows skipped:** bonds (`DBT`), derivatives and short rows add nothing.
    - **Direct match:** asset `BABA` (Stock, ISIN `US01609W1027`) and a fund row with that ISIN give symbol `BABA`,
      `direct`, with `price_count` from a 40-row `prices/BABA.parquet` (Review Focus 5).
    - **Manual survives sync:** after `set_manual_symbol(db, "JP3633400001", "7203.T")`, a second sync keeps
      `manual` and `7203.T`. `set_manual_symbol(db, key, None)` resets it to `pending` (Review Focus 4).
    - **Errors:** an unknown key raises "not found"; a bad symbol `"ab cd"` raises the format message.
    - **`coverage`:** counts correctly with one ok, one pending and one direct key.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_underlyings.py tests/test_database.py -q`.
  Expected: the new tests FAIL. The 2 pre-existing failures stay.
- [ ] **Step 3: Implement.** Also document both tables in `src/database/CLAUDE.md`, in the file layout and the
  methods list.
- [ ] **Step 4: Run** the same command. Expected: the new tests PASS, and only the 2 pre-existing failures remain.
- [ ] **Step 5: Commit** `feat: underlyings table built from fund holdings snapshots`.

### Task 3: OpenFIGI adapter and symbol mapping

**Files:**
- Create: `src/data/openfigi.py`, `tests/test_openfigi.py`
- Modify: `src/data/underlyings.py` (add `map_symbols` and the lock), `.env.example` (add `OPENFIGI_API_KEY=`)
- Test: `tests/test_underlyings.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces (`src/data/openfigi.py`):
  - **`class RateLimited(Exception)`**.
  - **`class OpenFigiClient`**:
    - **`__init__(self, api_key: str | None = None, session=None, sleep=time.sleep)`**. The key defaults to
      `os.environ.get("OPENFIGI_API_KEY") or None`.
    - **Batch size:** `batch_size` is 100 with a key and 10 without. `min_interval` is 0.25 s with a key and 2.4 s
      without.
    - **`map(self, jobs: list[dict]) -> list[dict]`** POSTs to `https://api.openfigi.com/v3/mapping`.
      - Header `X-OPENFIGI-APIKEY` only when there's a key.
      - It sleeps so consecutive calls are at least `min_interval` apart.
      - It returns OpenFIGI's per-job results (`{"data": [...]}`, `{"warning": ...}` or `{"error": ...}`), in job
        order.
      - On HTTP 429 it sleeps `ratelimit-reset` seconds (default 60) and retries, up to 2 retries, then raises
        `RateLimited`.
      - Other HTTP errors raise `RuntimeError` with the status code.
      - Jobs are `{"idType": "ID_ISIN"|"ID_CUSIP", "idValue": ...}`. Nothing else is sent.
- Produces (`src/data/underlyings.py`):
  - **`underlyings_lock(db)`** is a context manager: a non-blocking `fcntl` lock on
    `<data_dir>/.underlyings.lock`. When held, it raises `ValueError("Underlying symbols or prices are already being
    updated; try again when that finishes.")`. It follows the same pattern as `_refresh_lock` in
    `src/data/fund_holdings_refresh.py`.
  - **`map_symbols(db, client, now: str, deadline: float | None = None, retry_days: int = 7) -> dict`** returns
    `{"mapped": n, "unmapped": n, "remaining": n, "rate_limited": bool}`. The caller holds the lock.
    - **Candidates:** keys with `symbol_source == "pending"`, plus keys with `symbol_source == "none"` that have an
      ISIN or CUSIP and whose `mapped_at` is older than `retry_days`. Sorted by key.
    - **Jobs:** sent in chunks of `client.batch_size`, `ID_ISIN` when there is an ISIN, else `ID_CUSIP`.
    - **Each result:**
      - `choose_listing(data, isin, holding_currency)`. A row gives `symbol = yf_symbol(...)`,
        `symbol_source="openfigi"`, `exch_code`, `currency`, `price_status="pending"`.
      - A warning, error or no usable row gives `symbol_source="none"` and `price_status="none"`.
      - `mapped_at = now` either way.
    - **Persistence:** `save_underlyings` after **every** request (Review Focus 1).
    - **Stopping:** a `RateLimited` exception, or `time.monotonic() > deadline`, stops the loop and returns with
      `remaining` set. A rate limit does not mark the unsent keys (Review Focus 2).
    - **Manual rows are never touched.**

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_openfigi.py`, with a fake session recording posts and a fake `sleep`:
    - no key: header absent, `batch_size == 10`, and the second call sleeps to reach 2.4 s;
    - key: header present, `batch_size == 100`;
    - a 429 then 200 retries once after `ratelimit-reset`;
    - three 429s raise `RateLimited`;
    - a 500 raises `RuntimeError` naming 500;
    - the request body contains only `idType`/`idValue`.
  - `tests/test_underlyings.py`, with a `FakeFigi` returning canned per-ISIN results that reuse Task 1's Toyota and
    Tencent rows, plus a warning for one ISIN:
    - **Maps:** `7203.T` / `JPY` / `openfigi`. The warning ISIN gives `none` with `mapped_at` set.
    - **Rate limit:** `FakeFigi` raises `RateLimited` on its second call (`batch_size=1`). The result has
      `rate_limited=True` and `remaining=1`. The first key is saved as mapped and the second is still `pending`.
      A second `map_symbols` run maps it.
    - **Resume after a crash:** `FakeFigi` raises `KeyboardInterrupt` on call 2. The first key is persisted, and
      `get_underlyings()` reads fine.
    - **Retry window:** a `none` row with `mapped_at` 3 days ago is not retried; 8 days ago it is.
    - **Manual rows are skipped.**
    - **Lock:** with the lock held through `fcntl` in the test, `underlyings_lock(db)` raises the message.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_openfigi.py tests/test_underlyings.py -q`.
  Expected: FAIL.
- [ ] **Step 3: Implement.** `requests` is already installed through yfinance; add it to `pyproject.toml`
  dependencies explicitly if it isn't listed (`uv add requests`).
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: map underlying ISINs to exchange symbols through OpenFIGI`.

### Task 4: Underlying and FX price collection

**Files:**
- Create: `src/data/underlying_prices.py`, `tests/test_underlying_prices.py`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces (`src/data/underlying_prices.py`):
  - **`class YFinancePriceSource`** with
    **`download(self, symbols: list[str], start: str) -> tuple[pd.DataFrame, dict[str, str]]`**:
    - It calls `yf.download(symbols, start=start, auto_adjust=True, progress=False, threads=True)` and returns the
      wide `Close` frame. A single symbol is returned as a one-column frame.
    - It also returns a copy of `yfinance.shared._ERRORS` for these symbols.
    - It raises `RateLimited` (from `src.data.openfigi`) when any error message contains `"Rate limit"` or
      `"Too Many Requests"`, or when yfinance raises `YFRateLimitError`.
  - **`history_start(db) -> str`**: the earliest first date over the price files of directly held, non-cash assets,
    or today − 5 years when there are none. (Today's live data gives `2021-05-10`.)
  - **`collect_underlying_prices(db, source, today: str, batch_size: int = 200, deadline: float | None = None,
    pause: float = 1.0, sleep=time.sleep) -> dict`** returns
    `{"downloaded": n, "no_data": n, "fx": [codes], "remaining": n, "rate_limited": bool}`. The caller holds
    `underlyings_lock`.
    - **Targets:** rows with a symbol whose `symbol_source != "direct"`, whose `price_status != "direct"`, and whose
      `prices_tried_at` is not `today`. `no_data` rows are retried only when `prices_tried_at` is 7 or more days ago.
    - **Start date:** `history_start(db)` for symbols with no stored prices, `last_price_date − 7 days` otherwise.
      Batches are grouped by start date.
    - **After each batch:**
      - `upsert_underlying_prices` with the non-NaN closes.
      - Update each target's `price_status` (`ok` when rows arrived; `no_data` when none arrived, or yfinance
        reported an error for it), `first_price_date`, `last_price_date`, `price_count` (from
        `underlying_price_stats`), and `prices_tried_at = today`.
      - `save_underlyings`.
      - `sleep(pause)`.
    - **Stopping:** `RateLimited` stops with `rate_limited=True` and marks nothing in the failed batch. The deadline
      stops between batches.
    - **FX after the symbols:** for every distinct `currency` other than USD among rows with `price_status == "ok"`,
      download `fx_symbol(currency)` the same way into the same store. `fx` lists the codes that have data. The FX
      download is skipped if the run was stopped.
  - **`get_fx_rates(db, currencies: list[str], start: str | None = None) -> pd.DataFrame`**: wide, columns are
    currency codes, values are USD per unit. It reads `fx_symbol` from the store. A `USD` column of 1.0 is included
    when asked.

- [ ] **Step 1: Write the failing tests** in `tests/test_underlying_prices.py`. Use a `FakeSource` that returns
  deterministic closes for known symbols, nothing for `DEAD.L`, an error entry for `ERR.T`, and can be told to raise
  `RateLimited` on call N.
  - **First fill:** three pending symbols download from `history_start`. They become `ok` with `price_count`, while
    `DEAD.L` and `ERR.T` become `no_data`. The store holds only the good symbols.
  - **Incremental:** a second run on a later `today` asks from `last_price_date − 7 days`, and the store has no
    duplicate (`symbol`, `date`).
  - **Same day:** a second run on the same `today` downloads nothing.
  - **Retry window:** `no_data` is not retried after 3 days; after 7 days it is.
  - **Rate limit mid-run:** `batch_size=1` with a rate limit on call 2. The first symbol is `ok`; the rest are still
    `pending` with no `prices_tried_at`; `rate_limited=True`. The next run finishes them (Review Focus 1 and 2).
  - **Direct symbols are never requested:** BABA is `direct` and the fake records no request for `BABA`
    (Review Focus 5).
  - **FX:** after `7203.T` (JPY) is ok, `JPYUSD=X` is requested. `get_fx_rates(db, ["JPY", "USD"])` returns both
    columns.
  - **`history_start`:** uses the earliest direct price file and ignores Cash.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/test_underlying_prices.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: collect underlying and FX prices in resumable batches`.

### Task 5: Jobs and CLI

**Files:**
- Modify: `src/production.py`, `src/cli.py`, `README.md` (one paragraph), `src/data/CLAUDE.md`
- Test: `tests/services/test_production.py`, `tests/test_cli_underlyings.py` (create)

**Interfaces:**
- Consumes: Tasks 2–4, and `refresh_fund_holdings` from plan 2h-a.
- Produces:
  - **`update_underlyings(db, figi_client, price_source, minutes: float | None) -> dict`** in
    `src/data/underlyings.py`.
    - Under `underlyings_lock`: `sync_underlyings`, then `map_symbols`, then `collect_underlying_prices`, sharing
      one deadline (`time.monotonic() + minutes*60`, or none).
    - It returns `{"sync": ..., "map": ..., "prices": ..., "coverage": coverage(db)}`.
    - Prices still run after mapping stops on the deadline or a rate limit, for the symbols that are already known.
  - **`JOB_REGISTRY["collect_underlying_prices"]`**:
    - Callable `update_underlyings(db, OpenFigiClient(), YFinancePriceSource(), minutes=30)`.
    - Interval `60 * 24` (daily), inserted directly after `collect_prices`.
    - Description `"Map fund holdings to exchange symbols and collect their prices and FX rates (30-minute budget;
      resumes where it stopped)."`.
  - **`_refresh_fund_holdings_job`** also runs `update_underlyings(db, OpenFigiClient(), YFinancePriceSource(),
    minutes=30)` after the refresh, so new holdings are mapped within the same week. If the lock is held, it records
    `"underlyings": "skipped: already running"` instead of failing the job.
  - **CLI:** `invest-monitor underlyings update [--data-dir DIR] [--minutes N]` (no limit by default) runs
    `update_underlyings` and prints the returned dict's counts as lines. It is meant for the long first fill.
    `invest-monitor underlyings status [--data-dir DIR]` prints `coverage(db)`.

- [ ] **Step 1: Write the failing tests.**
  - `test_production.py`: the job is registered, its interval is daily, it comes right after `collect_prices` in
    `JOB_REGISTRY` order, and the description matches.
  - `test_cli_underlyings.py`, using `CliRunner` with `monkeypatch` replacing `OpenFigiClient` and
    `YFinancePriceSource` in the CLI module with fakes, on a tmp data dir with one fund snapshot:
    - `update` exits 0 and prints `priced`;
    - `status` prints the three counts.
  - The holdings job with the lock held returns the `skipped` note and still reports the refresh.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_production.py tests/test_cli_underlyings.py -q`.
  Expected: FAIL.
- [ ] **Step 3: Implement.**
  - **README:** one paragraph stating that the first fill can take an hour, that `invest-monitor underlyings update`
    does it in one go, and that `OPENFIGI_API_KEY` in `.env` makes it faster.
  - **`src/data/CLAUDE.md`:** one-liners for `symbols.py`, `openfigi.py`, `underlyings.py` and
    `underlying_prices.py`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: daily underlying-prices job and underlyings CLI`.

### Task 6: Fund holdings API: % priced, symbols, manual override

**Files:**
- Modify: `src/services/fund_holdings.py`, `src/services/schemas/fund_holdings.py`, `src/api/routers/fund_holdings.py`,
  `src/api/CLAUDE.md`
- Test: `tests/services/test_fund_holdings.py`, `tests/api/test_fund_holdings_route.py`

**Interfaces:**
- Consumes: Task 2 (`underlying_key`, `set_manual_symbol`, `coverage` and `MIN_PRICES`) and Task 3
  (`underlyings_lock`).
- `refresh` and `upload_csv` now call `sync_underlyings(db)` after storing, inside `underlyings_lock`, so new holdings
  show up at once; it needs no network. When the lock is held, they skip the sync and say nothing; the running
  update picks the keys up on its next run.
- `set_symbol` takes `underlyings_lock` too. When it is held, the lock's "already being updated" message becomes a
  400.
- Produces:
  - **`FundStatus.priced_pct: float | None`** is the share of positive `weight` in the in-use snapshot whose row's key
    is priced, or `None` with no snapshot. The in-use snapshot is the one `FundStatus` already reports.
  - **`FundHoldingsList.underlyings: UnderlyingCoverage`** has `total`, `mapped`, `priced` and
    `last_priced_at: str | None` (the max `prices_tried_at`).
  - **`HoldingRow`** gains:
    - `underlying_key: str | None`;
    - `symbol: str | None`;
    - `symbol_source: str | None`;
    - `priced: bool` (false for rows with no key or no underlyings row).
  - **`PUT /fund-holdings/underlyings/{key}/symbol`** takes the body `SymbolRequest {symbol: str | None}` and returns
    `UnderlyingRow` (`key`, `symbol`, `symbol_source`, `currency`, `price_status`, `price_count`).
    - The service is `set_symbol(data_dir, key, symbol)`, wrapping `set_manual_symbol`.
    - A blank string means `None`. An unknown key gives 404; a bad symbol gives 400.
    - It is not rate-limited, since there's no network.

- [ ] **Step 1: Write the failing tests.**
  - **Service:**
    - `priced_pct`: a fund with three rows (weights 0.5, 0.3 and 0.2), where the first two keys are priced (40
      stored closes) and the third is pending, gives `0.8`. A fund with no snapshot gives `None`.
    - Holdings page rows carry `symbol`/`priced`.
    - `upload_csv` adds the new keys to `underlyings`.
    - `set_symbol` sets and clears a symbol.
  - **Route:**
    - `PUT` with `{"symbol": "7203.T"}` gives 200 with `manual`;
    - an unknown key gives 404;
    - `{"symbol": "a b"}` gives 400;
    - a key containing `:` (`TICKER:ZENO`) round-trips URL-encoded;
    - `GET /fund-holdings` has `underlyings.total`.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_fund_holdings.py tests/api/test_fund_holdings_route.py -q`.
  Expected: FAIL.
- [ ] **Step 3: Implement.** Add the route and the new fields to the `/fund-holdings` row of `src/api/CLAUDE.md`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: % priced, holding symbols and manual symbol override on /fund-holdings`.

### Task 7: Demo underlyings

**Files:**
- Modify: `src/demo.py`
- Test: `tests/services/test_demo.py`

**Interfaces:**
- Consumes: Task 2.
- Produces: after the demo seed writes holdings (plan 2h-a, `src/demo.py`), it calls `sync_underlyings(db)`. Then:
  - **ACME, BDRK and CRST** become `direct`, since they are demo stocks with prices.
  - **ZENO** gets `set_manual_symbol(db, "TICKER:ZENO", "ZENO")`, then synthetic closes (the same generator the demo
    uses for its stocks, seeded, on the demo's price dates) through `upsert_underlying_prices`. Its `price_status`
    becomes `ok`, with `price_count` set.
  - **"Nimbus"** (ISIN only) stays `pending`, so the demo shows an unpriced name.
  - Nothing reaches the network. This only runs when `with_prices=True`.

- [ ] **Step 1: Write the failing test.** After `seed(tmp)`:
  - `coverage` has `priced >= 4` and `total >= 5`;
  - ZENO is `ok` with `price_count >= 30`;
  - the Nimbus key is `pending`;
  - `reset` + `seed` gives the same counts.
- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_demo.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat: demo funds' underlyings are priced`.

### Task 8: Fund holdings screen: % priced, symbols, manual override

**Files:**
- Modify: `web/packages/frontend/src/api.ts`, `web/packages/frontend/src/views/FundHoldings.tsx`, `web/CLAUDE.md`

**Interfaces:**
- Consumes: Task 6.
- Produces:
  - **`api.ts`:**
    - New types `UnderlyingCoverage` and `UnderlyingRow`.
    - `FundStatus.priced_pct` and `FundHoldingsList.underlyings`.
    - `HoldingRow.underlying_key`, `symbol`, `symbol_source` and `priced`.
    - **`setUnderlyingSymbol(key: string, symbol: string | null): Promise<UnderlyingRow>`** with the path built as
      `` `/fund-holdings/underlyings/${seg(key)}/symbol` ``.
  - **Screen:**
    - **Funds table:** a **% priced** column (`—` when null).
    - **Summary line:** adds "N of M underlyings priced" and, when set, "prices updated <date>". When `priced` is 0
      and `total` > 0, it adds: "Run `invest-monitor underlyings update` once to fill prices (about an hour)."
    - **Holdings table:** a **Symbol** column showing the symbol (or "—"), a small source tag (`holding`, `OpenFIGI`,
      `manual`, `direct`) and a priced mark.
    - **Manual symbol:** rows with an `underlying_key` have **Set symbol**, an inline input with Save and Cancel.
      Save calls `setUnderlyingSymbol`. Manual rows also have **Clear**. After a save, the holdings page and the
      list are refetched (bump the existing nonce). A server error shows inline in the row. An in-flight ref guards
      against double clicks.

- [ ] **Step 1: Implement** the types, the function, the columns and the inline edit.
- [ ] **Step 2: Run** `cd web && npm run build && npm run typecheck && npm run lint`. Expected: all exit 0, with no
  new lint warnings in the files changed.
- [ ] **Step 3: Commit** `feat: Fund holdings shows % priced and lets you set a symbol`.

### Task 9: Live check, browser check and docs

**Files:**
- Modify: `docs/superpowers/parity/checklist.md`, `src/data/symbols.py` (exchange rows only, when the live check
  finds a missing one)

- [ ] **Step 1: Live check on a scratch copy.**
  - **Setup:**
    - Copy the real `data/` to a scratch folder with `cp -a`.
    - Checksum (sha256) the real `data/` and `data_demo/` before and after; they must be identical.
    - Never open the real folders with `Database`.
  - **Bounded run:** `invest-monitor underlyings update --data-dir <scratch>/data --minutes 12`.
  - **Record:**
    - `sync` counts, keys by `symbol_source`, keys mapped by OpenFIGI in the window, and the requests sent.
    - Batches downloaded, `ok`/`no_data` counts, and FX codes.
    - Every `exchCode` seen in OpenFIGI answers that is not in `EXCHANGES`, with how many keys it would have mapped.
      Add the ones covering more than 20 keys to the table, with a test row each, and re-run the Task 1 tests.
  - **Spot-check** these symbols and that each has closes: `7203.T`, `NESN.SW`, `0700.HK`, `005930.KS`, `SHEL.L`,
    and `BRK-B` (or whichever of them the held funds contain; record the ones that are absent).
  - **Resume:** run the same command again for 3 minutes and confirm that `remaining` went down and nothing was
    re-requested.
  - **Second bounded run:** kill a run (`timeout -s INT 60`), then run again. Confirm that the files read and that
    progress continued.
- [ ] **Step 2: Browser check** (headless Chromium against the scratch API and the freshly seeded scratch demo):
  1. Demo Fund holdings shows % priced on DMND/FRTS and "N of M underlyings priced".
  2. Holdings for FRTS show ZENO as manual and priced, and Nimbus with no symbol.
  3. Set Nimbus's symbol to `NMBS.L`. The row shows `manual`, not priced. Clear returns it to "—".
  4. A bad symbol (`a b`) shows the inline error.
  5. On the live scratch copy, VTI shows a % priced above 90% after the bounded run, or record the actual figure
     with the reason.
  6. No page errors, and no horizontal overflow at 400 px.
- [ ] **Step 3: Docs.**
  - **Checklist:** in the Look-through row, change "partial (plan 2h-a)" to "partial (plans 2h-a, 2h-b)". Add a
    "Verified in plan 2h-b" section with the live counts and the resume behaviour.
  - Make sure `src/api/CLAUDE.md`, `src/database/CLAUDE.md`, `src/data/CLAUDE.md` and the README match the code.
- [ ] **Step 4: Full suite** `uv run --extra dev python -m pytest -q`. Expected: only the 2 pre-existing failures.
  Also run `cd web && npm run build && npm run typecheck && npm run lint` (exit 0) and
  `git grep -n -i "openfigi_api_key=" -- ':!.env.example'` (no key value).
- [ ] **Step 5: Commit** `docs: underlying symbols and prices (plan 2h-b)`.
