# Rayfin Front End, Plan 2e: benchmarks on Attribution, and a Prices screen

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Attribution gets a period picker and benchmark overlays that say when a benchmark is built from only some of its tickers, and a new Prices screen shows price, cumulative-return and daily-return lines for tickers picked from the current scope.

**Architecture:** Two additive API changes: benchmark responses report which proxy tickers had prices, and a new `GET /prices/returns` computes daily and cumulative returns server-side. The app gains a `prices` view and extends `Attribution.tsx`; `LineChart` learns dashed lines and a value format.

**Tech Stack:** Python 3 / FastAPI / pydantic / pandas, pytest; React + TypeScript (Rayfin scaffold, Vite), oxlint; Playwright for the browser check.

**Spec:** `docs/superpowers/specs/2026-12-29-benchmarks-and-prices-design.md`

## Global Constraints

- Branch `feature/benchmarks-prices` (exists, spec committed). Tests first, commit after each task, commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Baseline: 3 known failures in `tests/test_database.py`, 683 passing after plan 2d. No new failures.
- Service errors are `ValueError`s phrased for `src/api/errors.py` ("not found" → 404, else 400). Routers don't catch.
- No return arithmetic in TypeScript. Aligning a series to a date axis, rescaling prices to 100 for display, and subtracting two API-supplied returns are display, not return arithmetic (spec items 6 and 10).
- Time series use `None` for missing samples (`src/services/CLAUDE.md`).
- Changes are additive: existing fields of `BenchmarkReturnsSeries` and `BenchmarkStats` keep their meaning.
- **My call (not in spec):** Attribution's benchmark lines come from `/benchmarks/{name}/returns?start=` and are aligned to the attribution dates in the browser by date string. `/benchmarks/{name}/compare/{portfolio}` is not used: its portfolio side is the stored since-inception `cum_return`, not rebased to the window.

## Review Focus

1. **Benchmark names containing `/`** (`60/40 Classic`) requested from the browser with `seg()` (`%2F`) must reach the `{name:path}` route, not 404. Test in Task 1.
2. **A benchmark with no prices at all** (Larry on live; every benchmark on demo) → `proxies_used == []`, stats `None`, no line, a row that says so. Test in Task 1; screen in Task 4.
3. **All picked tickers missing on Prices** (cash, par bonds) → 200 with empty `dates` and every ticker in `missing`; the screen shows a message, not a blank chart or an error card. Test in Task 2; screen in Task 3.
4. **A ticker that starts mid-window** starts its cumulative line at 0%, and its daily return before its first price is `null`, not 0. Test in Task 2.
5. **Attribution period with no metrics inside it** (1M when metrics are stale) → the existing "No recorded history" state, not a crash; benchmarks still listed. Browser check in Task 5.

---

### Task 1: Benchmark proxy coverage

**Files:**
- Modify: `src/services/schemas/benchmark.py` (`BenchmarkReturnsSeries`, `BenchmarkStats`)
- Modify: `src/services/benchmarks.py` (`benchmark_returns`, `benchmark_stats`)
- Test: `tests/services/test_benchmarks.py`, `tests/api/test_benchmarks.py`

**Interfaces:**
- Produces: `proxies_used: list[str] = []` and `proxies_missing: list[str] = []` on both models, in the benchmark's recipe order. A proxy counts as used when it has at least one price on or after `start`. `compare_to_benchmark`'s nested `benchmark_stats` gets them too (it calls `benchmark_stats`).

- [ ] **Step 1: Failing tests.** In `tests/services/test_benchmarks.py`, a fixture `bench_dir(tmp_path)` copies `data_demo`, writes `prices/VTI.parquet` (index name `date`, column `price`, 300 business days from 2024-01-02, rising 0.1% a day), and calls `reset_db_cache()` before and after.

```python
def test_partial_benchmark_reports_missing_proxy(bench_dir):
    r = benchmark_returns(bench_dir, "60/40 Classic")
    assert r.proxies_used == ["VTI"] and r.proxies_missing == ["BND"]
    s = benchmark_stats(bench_dir, "60/40 Classic")
    assert s.proxies_used == ["VTI"] and s.proxies_missing == ["BND"]

def test_benchmark_with_no_prices_reports_all_missing(bench_dir):
    s = benchmark_stats(bench_dir, "Larry Portfolio (Swedroe)")
    assert s.proxies_used == [] and s.proxies_missing == ["IJS", "IEI"]
    assert s.period_return is None

def test_proxy_before_start_counts_as_missing(bench_dir):
    s = benchmark_stats(bench_dir, "60/40 Classic", start="2030-01-01")
    assert s.proxies_used == []
```

In `tests/api/test_benchmarks.py`: `test_slash_name_encoded_reaches_route` — `GET /benchmarks/60%2F40%20Classic/stats` with `X-Data-Dir: data_demo` is 200 and `body["proxies_missing"] == ["VTI", "BND"]`.

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_benchmarks.py tests/api/test_benchmarks.py -q` → FAIL (`AttributeError`/`KeyError` on `proxies_used`).

- [ ] **Step 3: Implement** a private `_proxy_coverage(bench, db, start_str) -> tuple[list[str], list[str]]` in `src/services/benchmarks.py` that reads `db.get_historical_prices(bench.proxies, start_date=start_str)` and splits proxies by whether their column has any non-null value; fill both fields in `benchmark_returns` and `benchmark_stats`.

- [ ] **Step 4: Run** `uv run --extra dev python -m pytest tests/services tests/api -q` → PASS.

- [ ] **Step 5: Commit** — `feat: benchmarks report which proxies had prices`

### Task 2: `GET /prices/returns`

**Files:**
- Modify: `src/services/schemas/price.py` (add `PriceReturns`), `src/services/prices.py` (add `get_price_returns`), `src/api/routers/prices.py` (route)
- Test: `tests/services/test_prices.py`, `tests/api/test_prices.py`

**Interfaces:**
- Produces: `PriceReturns(tickers: list[str], dates: list[date], prices: dict[str, list[float | None]], daily_returns: dict[str, list[float | None]], cumulative_returns: dict[str, list[float | None]], missing: list[str])`.
- Produces: `prices.get_price_returns(data_dir: str, tickers: list[str], start: date | str | None = None) -> PriceReturns`. More than 20 tickers → `ValueError("At most 20 tickers per request.")`; an invalid ticker (`src.services.tickers.is_valid_ticker`) → `ValueError` naming it. Both 400.
- Produces: `GET /prices/returns?tickers=A,B&start=YYYY-MM-DD` → `PriceReturns`, reusing `_parse_tickers`.

- [ ] **Step 1: Failing tests** in `tests/services/test_prices.py` with a `tmp_path` copy of `data_demo` and two written price files on business days `D0=2024-01-02, D1, D2`: `AAA` = 100, 110, 99 on all three; `BBB` = 50, 55 on D1, D2 only.

```python
def test_returns_daily_and_cumulative(ret_dir):
    r = get_price_returns(ret_dir, ["AAA", "BBB", "ZZZ"])
    assert r.daily_returns["AAA"] == [None, pytest.approx(0.10), pytest.approx(-0.10)]
    assert r.cumulative_returns["AAA"] == [0.0, pytest.approx(0.10), pytest.approx(-0.01)]
    # Starts mid-window: null before its first price, then 0%.
    assert r.daily_returns["BBB"] == [None, None, pytest.approx(0.10)]
    assert r.cumulative_returns["BBB"] == [None, 0.0, pytest.approx(0.10)]
    assert r.missing == ["ZZZ"] and r.prices["ZZZ"] == [None, None, None]

def test_start_rebases_cumulative(ret_dir):
    r = get_price_returns(ret_dir, ["AAA"], start=D1)
    assert r.cumulative_returns["AAA"] == [0.0, pytest.approx(-0.10)]

def test_all_missing_is_empty_not_error(ret_dir):
    r = get_price_returns(ret_dir, ["ZZZ"])
    assert r.dates == [] and r.missing == ["ZZZ"]

def test_more_than_20_tickers_refused(ret_dir):
    with pytest.raises(ValueError, match="At most 20"):
        get_price_returns(ret_dir, [f"T{i}" for i in range(21)])
```

In `tests/api/test_prices.py`: `/prices/returns?tickers=<a demo ticker>` is 200 with equal-length lists; 21 tickers is 400; a bad ticker (`a/b`) is 400.

- [ ] **Step 2: Run** `uv run --extra dev python -m pytest tests/services/test_prices.py tests/api/test_prices.py -q` → FAIL (import error / 404).

- [ ] **Step 3: Implement.** Build on `get_price_history`. Per ticker: daily return = change from the previous *stored* price (drop nulls, `pct_change`, reindex back, so a gap does not produce 0); cumulative = price ÷ first non-null price in the window − 1; NaN → `None`. Missing = requested tickers with no non-null price.

- [ ] **Step 4: Run** `uv run --extra dev python -m pytest tests/services tests/api -q` → PASS.

- [ ] **Step 5: Commit** — `feat: GET /prices/returns`

### Task 3: Prices screen

**Files:**
- Create: `web/packages/frontend/src/views/Prices.tsx`
- Modify: `web/packages/frontend/src/api.ts` (`PriceReturns` type, `fetchPriceReturns`), `components/LineChart.tsx`, `App.tsx` (view `prices`, nav after Performance, title "Prices")

**Interfaces:**
- Consumes: Task 2's route; `fetchDashboard(dataDir, portfolio, group)` for the ticker list.
- Produces: `fetchPriceReturns(tickers: string[], start: string | null, dataDir?: string) => Promise<PriceReturns>`. `LineSeries` gains `dash?: boolean`; `LineChart` gains `format?: 'pct' | 'usd' | 'index'` (default `'pct'`, today's behaviour) used for y ticks and the hover value.

- [ ] **Step 1: LineChart.** `dash` draws the stroke with `strokeDasharray="6 4"`; `format` picks tick/hover text: `pct` as today, `usd` via `usd()` from `lib.ts`, `index` as a plain number with no decimals. Existing callers unchanged.
- [ ] **Step 2: Screen.** Props `{ dataDir, portfolio, group }`. Ticker options: `fetchDashboard` holdings collapsed to one per ticker, summed `market_value`, largest first; the five largest start picked. Picker: toggle buttons (`className="seg"`, `aria-pressed`). Periods 1M / 3M / 6M / 1Y / All, default 1Y, start computed like `startFor` in `Performance.tsx`. "Scale to 100" checkbox, on by default: each price ÷ its first non-null price in the response × 100 (`format="index"`); off → `format="usd"`. Three cards: Price, Cumulative return, Daily returns (all `LineChart`, colour per ticker from the palette tokens, following the entity not its rank). `missing` named in a `.note` under the charts; if every picked ticker is missing, one card says none of them has stored prices and to run Collect prices. Nothing picked → a card asking to pick a ticker. Error, loading and loaded states as the other views (`status === 0` hint only).
- [ ] **Step 3: Check** — `cd web && npm run build && npm run typecheck && npm run lint`: clean, lint warning count unchanged (12).
- [ ] **Step 4: Commit** — `feat: Prices screen`

### Task 4: Benchmarks on Attribution

**Files:**
- Modify: `web/packages/frontend/src/api.ts` (`fetchAttribution` takes `start`; `BenchmarkInfo`, `BenchmarkReturns`, `BenchmarkStats` types; `fetchBenchmarks`, `fetchBenchmarkReturns`, `fetchBenchmarkStats` — names built with `seg()`), `views/Attribution.tsx`

**Interfaces:**
- Consumes: Task 1's `proxies_used` / `proxies_missing`; Task 3's `dash` on `LineSeries`.
- Produces: `fetchAttribution(portfolio: string, dataDir?: string, topN = 10, start?: string | null)`.

- [ ] **Step 1: Period.** Buttons 1M / 3M / 6M / 1Y / YTD / All, default All, start counted back from today (YTD = Jan 1 of this year). It is sent as `start` to attribution and every benchmark request; changing it refetches all of them.
- [ ] **Step 2: Benchmarks.** Catalogue from `fetchBenchmarks()` as toggle buttons, none picked. For each picked: returns and stats with the same `start`. Its cumulative line is aligned to `rep.dates` by ISO date (null where the benchmark has no date), drawn dashed, labelled `<name> (benchmark)`.
- [ ] **Step 3: Stats table** (only when something is picked): Benchmark, Period return, Annualised vol, Max drawdown, Proxies with prices (`used of total`). Under a partial row: "Built from VTI only; BND has no prices. Run `invest-monitor benchmarks fetch`." (names joined from the two lists). No prices at all: "No prices for any of its tickers" and no line.
- [ ] **Step 4: vs first benchmark.** A stat in the hero row, `vs <first picked>`: `rep.cumulative_return − stats.period_return`, shown with `pct()`; hidden when the benchmark's return is `null`. The hero note keeps saying returns aren't comparable across accounts.
- [ ] **Step 5: Check** — build, typecheck, lint as in Task 3.
- [ ] **Step 6: Commit** — `feat: benchmarks and a period picker on Attribution`

### Task 5: Browser check and docs

**Files:**
- Modify: `docs/superpowers/parity/checklist.md`, `src/api/CLAUDE.md` (endpoint table: `/prices/returns`; benchmark coverage fields), `web/CLAUDE.md` (screens table: Prices; Attribution benchmarks)

- [ ] **Step 1: Browser run** — Playwright in headless Chromium, API from a temp working directory over a **scratch copy of `data_demo`** used as both `data` and `data_demo`, plus copies of the live `prices/VTI.parquet` and `prices/TLT.parquet` placed in the scratch copies so benchmarks have partial data. Checksum `data/` and `data_demo/` before and after; unchanged. Check:
  - Prices: under All, five tickers picked, three charts drawn; toggling a ticker changes the lines; Scale to 100 off shows `$` ticks; 1M vs All changes the x range; under a group and under a portfolio the options are that scope's tickers; a cash ticker (e.g. from `Demo Cash & CDs`) picked alone shows the "no stored prices" card.
  - Attribution on Demo Brokerage: period buttons refetch; picking 60/40 draws a dashed line and a row "1 of 2" with the BND warning; picking Larry shows "No prices for any of its tickers" and no line; `vs 60/40 Classic` stat appears; 1M on stale metrics shows the no-history state without a page error.
  - No horizontal overflow at 400 px on Prices and Attribution; no page errors.
- [ ] **Step 2: Docs.** Checklist: Performance attribution → `ported, verified (plan 2e)` with the partial-benchmark warning noted; Price History tab → `ported, verified (plan 2e)` (Prices screen). Add "Verified in plan 2e". Update the CLAUDE.md files as listed.
- [ ] **Step 3: Full suite** — `uv run --extra dev python -m pytest -q`: no failures beyond the baseline.
- [ ] **Step 4: Commit** — `docs: mark benchmarks and prices ported`

Stop only the processes started here. Nothing is pushed and no PR is opened unless asked.
