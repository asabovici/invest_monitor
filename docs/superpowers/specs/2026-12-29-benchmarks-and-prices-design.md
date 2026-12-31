# Benchmarks on Attribution, and a Prices screen

Status: draft for approval. Date: 2026-12-29. Part of the Rayfin front-end spec
(`2026-12-27-rayfin-frontend-design.md`), checklist rows "Performance attribution"
(benchmarks todo) and "Price History tab" (price chart todo).

## Intent

Two Streamlit features the new app still lacks, both needed to retire Streamlit:

1. **Benchmarks on Attribution** (`src/app.py:1210-1340`): a period picker, benchmark
   overlays on the cumulative-return chart, a stats table per benchmark, and the
   portfolio's return against the first benchmark.
2. **Price History** (`src/app.py:2546-2604`): for the tickers picked from the loaded
   portfolio or group, a price chart, a cumulative-return chart and a daily-return chart.

## Decided by the user

- **Prices:** several tickers at once; all three charts are lines; tickers come from
  the current scope (portfolio, group or All).
- **Partial benchmarks are shown with a warning** naming the tickers that have no
  prices, not hidden and not refused.
- **A new "Prices" screen**, not a section of Performance.
- **Returns are computed on the server**: a new `GET /prices/returns`.

## Approaches considered

- Prices on a new screen (chosen) vs. a section of Performance (two period pickers on one
  page).
- Returns on the server (chosen, per the spec's "no financial logic in TypeScript") vs.
  compounding `/prices/history` in the browser.
- Partial benchmarks: warn (chosen) vs. hide (leaves one benchmark on the live data
  today) vs. refuse in the API (changes behaviour for the CLI and Streamlit).

## Why the warning matters (found during design)

Of the 13 benchmark proxy tickers only VTI, TLT and VTV have price files in the live
dataset. `src/benchmarks.py` renormalises weights over the proxies that have data, so
"60/40 Classic" and "3-Fund Bogle" are both 100% VTI today (same +45.2%), and "Larry
Portfolio" has no data. The demo dataset has no benchmark prices at all. Running
`invest-monitor benchmarks fetch` fills them; that writes live data and is the user's call.

## Goals

- `BenchmarkReturnsSeries` and `BenchmarkStats` gain `proxies_used: list[str]` and
  `proxies_missing: list[str]` (additive; existing clients unaffected).
- `GET /prices/returns?tickers=A,B&start=YYYY-MM-DD` returns, aligned to one ascending
  date list: `prices`, `daily_returns` and `cumulative_returns` per ticker, plus
  `missing` (requested tickers with no price data in the window).
- Attribution screen: period picker, benchmark picker, dashed benchmark lines, a
  benchmark stats table with the warning, and "vs <first benchmark>".
- Prices screen: ticker picker, period picker, "Scale to 100" toggle, three line charts.

## Non-goals

- Fetching benchmark or ticker prices from the app (collect prices is plan 3).
- Attribution or benchmarks under a group or All (Attribution stays per portfolio).
- Cleaning bad price ticks on the Prices screen: it shows the stored prices, as Streamlit does.

## Anti-goals

- A benchmark line labelled "60/40" that is silently something else.
- Return arithmetic in TypeScript.

## Behaviour (my calls; change any)

**`/prices/returns`**
1. Up to 20 tickers per request (400 above that); tickers validated like elsewhere.
2. Daily return is the simple change from the previous stored price; the first point is
   `null`. Cumulative return starts at 0 at each ticker's first price in the window (so a
   ticker listed mid-window still starts at 0%). Missing samples are `null`
   (time-series NaN convention in `src/services/CLAUDE.md`).
3. A ticker with no prices in the window is listed in `missing`, not an error. All tickers
   missing is a 200 with empty dates.

**Prices screen**
4. Nav item "Prices", after Performance. Ticker options are the scope's holdings from
   `/dashboard` (one entry per ticker, ordered by value). Initially the 5 largest are
   picked. Tickers the server reports as `missing` are named in a note under the charts.
5. Period buttons 1M / 3M / 6M / 1Y / All, default 1Y, counted back from today.
6. "Scale to 100" is on by default: each line divided by its first price in the window,
   times 100. This is a display rescale of prices the server sent, not a return
   calculation. Off shows dollar prices.

**Attribution**
7. Period buttons 1M / 3M / 6M / 1Y / YTD / All, default All (today's screen), counted
   back from today and sent as `start` to the attribution endpoint and to every benchmark
   request, so all lines start together.
8. Benchmark picker: toggle buttons for the catalogue, none picked by default. Each picked
   benchmark is a dashed line in a colour of its own.
9. Stats table per picked benchmark: period return, annualised volatility, max drawdown,
   and "proxies with prices" (e.g. `1 of 2`). A partial benchmark shows a warning row:
   "Built from VTI only; BND has no prices. Run `invest-monitor benchmarks fetch`." A
   benchmark with no data shows "No prices for any of its tickers" and no line.
10. A stat "vs <first picked benchmark>": the portfolio's period return minus the
    benchmark's. Both returns come from the API; the screen only subtracts one from the
    other, as Streamlit does. I count that as display, not return arithmetic.

## Left to the builder

Service function names, the response model name for `/prices/returns`, chart colours
(from the validated palette tokens), and the browser-check list in the style of earlier plans.
