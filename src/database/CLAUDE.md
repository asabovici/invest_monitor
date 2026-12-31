# Database — parquet-backed storage

A single class, `Database`, that owns every parquet file under a `data_dir`.
Other modules read/write only through it; nothing else opens parquet files
directly. Heavy reads use DuckDB; writes use pandas + pyarrow.

## File layout

Each `Database(data_dir)` materialises this tree (creating missing files
on first call via `_init_store`):

```
<data_dir>/
├── assets.parquet
├── constituents.parquet
├── portfolios.parquet
├── positions.parquet
├── trades.parquet
├── fund_holdings.parquet           # keyed (fund_ticker, as_of_date, source); source is csv or edgar
├── fund_holdings_refresh.parquet   # one row per fund: last EDGAR refresh attempt, status, message
├── underlyings.parquet             # one row per equity held inside a fund: identity, exchange symbol, price status
├── underlying_prices.parquet       # long (symbol, date, close) closes for those symbols
├── fund_profiles.parquet
├── sector_betas.parquet
├── daily_security_metrics.parquet
├── daily_portfolio_metrics.parquet
├── daily_attribution.parquet
├── groups.parquet
├── portfolio_groups.parquet
├── production_jobs.parquet
├── production_runs.parquet
└── prices/{TICKER}.parquet         # one file per ticker, DatetimeIndex
```

`data/CLAUDE.md` has the per-file column inventory.

## Core operations

| Method | Purpose | Reducer-style? |
|---|---|---|
| `add_asset(asset)` | Upsert one row in `assets.parquet` (and constituents). `cusip`, `isin` and `edgar_id` are nullable columns; a `None` in the passed asset keeps the stored value (clear one with an empty string) | Yes — last-write-wins on `ticker` |
| `get_asset(ticker)` | One stored asset with its constituents, or `None` | Exact ticker match |
| `save_portfolio(portfolio)` | Upsert portfolio metadata + **replace** all its positions | Replace semantics |
| `list_portfolios()` | DuckDB query, newest-first by `created_at` | — |
| `get_portfolio(name)` | DuckDB join positions + assets + constituents → domain `Portfolio` | Raises `ValueError` if missing |
| `delete_portfolio(name)` | Drop the portfolio and its rows in positions, trades, group memberships, daily portfolio metrics and daily attribution | Silent no-op if missing; irreversible |
| `record_trade(...)` | Append to `trades.parquet` + apply BUY/SELL with average-cost blending | — |
| `update_positions_direct(...)` | Replace positions without going through trades | Last-write-wins |
| `get_position` / `set_position` / `add_to_position` | Read, set or blend one position row; no ledger row, no asset write | `set_position` removes the row at quantity ≤ 1e-8 |
| `save_prices(ticker, df)` | Merge new dates into `prices/{ticker}.parquet`, last-write wins per date | — |
| `get_historical_prices(tickers, start)` | Join all per-ticker files; **cash-style backfill** for missing tickers | See below |
| `save_daily_*` / `get_daily_*` | Upsert keyed on `(date, ticker)` / `(date, portfolio_name, ticker)` | — |
| `save_fund_holdings`, `get_fund_holdings` | Multi-snapshot per `(fund_ticker, as_of_date, source)`; getters default to `sources=("csv",)` so Streamlit sees CSV rows only | — |
| `get_underlyings` / `save_underlyings` | The underlyings table (`UNDERLYING_COLUMNS`); save is atomic and keeps only those columns | — |
| `get_underlying_prices(symbols, start)` | Wide closes per symbol; a held asset's ticker is read from `prices/` | — |
| `upsert_underlying_prices(df_long)` / `underlying_price_stats()` | Merge on `(symbol, date)` keeping the last; per-symbol first/last/count | — |
| `rescale_underlying_prices(symbol, before_date, factor)` | Multiply a symbol's stored closes before a date (adjusted-close splice after a split or dividend) | — |
| `get_sector_betas` / `save_sector_betas` | Long-format pairwise betas | — |

## Invariants you must respect

- **`cost_basis` is always per share.** `record_trade` does
  average-cost blending. CSV ingestion divides total cost by quantity.
  If you store total cost anywhere, you'll double-multiply later.
- **`save_portfolio` replaces positions entirely.** Treat it like PUT,
  not PATCH. It keeps an existing portfolio's `created_at`, so replacing
  positions never reorders `list_portfolios` (newest created first). It
  used to overwrite `created_at` on every save, which made the list
  "most recently edited first"; that was dropped so a position edit changes
  position data only.
- **Path-dependent series are replaced whole, never upserted.**
  `daily_portfolio_metrics`, `daily_attribution` and
  `daily_security_metrics` carry running figures (`cum_return`,
  `drawdown`, `max_drawdown`) that are only meaningful relative to the
  first date of the window that produced them. Their writers use
  `_replace_parquet` (scoped by `portfolio_name` / `ticker`), not
  `_upsert_parquet`. Merging them per-date leaves one series holding rows
  compounded from two different baselines — the stored file then reports
  a confidently wrong total with no error anywhere. This was live: an
  incremental refresh had SCHAB at -1.18% when it had returned +46.77%.
  `AttributionEngine.refresh_all` therefore always recomputes from
  inception; its `start_date` and `full` arguments no longer truncate the
  window. If you add another column that accumulates, it belongs in a
  replace-scoped frame too.
- **Trade ledger is append-only.** Trades never get deleted, with one
  exception: `delete_portfolio` removes that portfolio's trades with it, so
  a portfolio re-created under the same name starts with no history. The
  positions table is *derived* from the ledger by `record_trade`'s
  applier — never edit positions directly when trades exist for the
  portfolio, or the next `AttributionEngine.refresh` (v2 trade replay)
  will overwrite them.

## Cash backfill quirk

`get_historical_prices(tickers)` returns a DataFrame with **all requested
tickers** as columns. When a ticker has no `prices/{TICKER}.parquet`:

- If *any* ticker has data → backfill the missing ticker with constant
  `1.0` aligned to the others' date index.
- If *all* tickers are missing and any of them is a Cash/CD ticker →
  synthesise a 252-day business-day index of `1.0`.
- Otherwise → a single row of `1.0` at today's date.

This is intentional — Cash and CDs are held at par, so `1.0` is correct
for them. The side effect is that *typos* in ticker names also become
`1.0`, which is documented in `services.schemas.price.LatestPriceResponse`.
If you need real "is this ticker known", call `get_all_tickers()`.

## Schema auto-migration

`_init_store()` checks each table's parquet schema (not its rows) for
missing columns and backfills with the defaults in `_MIGRATION_DEFAULTS`,
writing through `_write_parquet_atomic`. Currently:

```python
{"income_rate": 0.0, "payment_frequency": 1, "source": "csv"}
```

The dict is keyed by column name across all tables (only `fund_holdings` has `source`).
Adding a new column is safe across versions — bump the dict if the
column needs a sensible default. **Removing or renaming a column
requires manual migration.**

## Things not in this layer

- CSV parsing — `src/data/ingestion.py`
- Risk/exposure/income computation — `src/reporting.py`
- Daily-metrics refresh — `src/attribution.py`
- Price collection from yfinance — `src/collector.py`
- Service-layer wrappers — `src/services/`

If you're tempted to add domain logic here, push it into one of those
modules instead and keep `Database` as the dumb-storage layer.
