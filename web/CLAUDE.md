# Front end

Vite + React + TypeScript SPA, styled after ProjectionLab, talking to the
FastAPI app in `src/api/`. It lives in a Rayfin project: the React code is
`web/packages/frontend/`, and `rayfin-local` serves it. Rayfin's data layer,
functions and auth are **not** used; see `web/RAYFIN_NOTES.md`. It runs **alongside** the Streamlit dashboard —
Streamlit still owns agent chat and production
jobs, and nothing was removed from it.

Install `rayfin-local` first (see `RAYFIN_NOTES.md`), then:

```bash
uv run invest-monitor serve                  # API on :8000
cd web
npm install --legacy-peer-deps               # first time only (npm resolver bug)
npm run dev                                  # UI on :5173 via rayfin-local, proxies to the API
npm run build                                # tsc -b && vite build
npm run lint
```

## Screens

| View | Endpoint | Notes |
|---|---|---|
| `views/Dashboard.tsx` | `/dashboard` | Value series, donuts, stacked bars, holdings table |
| `views/Holdings.tsx` | `/dashboard` | Same payload, grouped by account or asset type |
| `views/Exposure.tsx` | `/exposure` | Look-through asset class + equity sector |
| `views/Risk.tsx` | `/risk` | Success ring, fan chart, trailing metrics |
| `views/Income.tsx` | `/income` | Projection by type, account and holding |
| `views/Performance.tsx` | `/performance` | Rebased cumulative returns, Top 10 / Bottom 10 / All holdings table |
| `views/Prices.tsx` | `/dashboard` + `/prices/returns` | Tickers from the scope (largest 5 picked to start, at most 20); price (Scale to 100 on by default, else `$`), cumulative and daily returns as lines; periods 1M-All. Tickers without stored prices are named in a note |
| `views/Attribution.tsx` | `/reports/attribution/{portfolio}` + `/benchmarks` | Per-portfolio; needs a scope. Period picker (1M-All) and benchmark picker sit in their own card in every state. Benchmarks are fetched from the portfolio's first day in the window, drawn dashed, and listed with "proxies with prices" and a warning when some are missing |
| `views/Projection.tsx` | `/risk` | Goal projection fan chart (same endpoint as Risk) |
| `views/Retirement.tsx` | `/wealth/presets` + `/wealth/projection` + `/dashboard` | Sequence-of-returns test: contributions until a retirement date, then fixed spending in today's dollars (after or before a flat tax), Monte Carlo (preset, runs, μ/σ per type, editable 6×6 correlations that mirror) or up to 3 deterministic periods kept contiguous over the horizon. Spending defaults to a 4% before-tax withdrawal of the scope's value, stated after a 15% tax, rounded to $1,000; reset on scope change. Recomputes 400 ms after an edit; stale responses ignored. "Show in today's dollars" is display only. `BandChart` draws P10-P90 with a retirement marker |
| `views/Stress.tsx` | `/scenarios/stress/{portfolio}` | Per-portfolio; one scenario at a time |
| `views/Correlation.tsx` | `/reports/correlation/{portfolio}` | Per-portfolio heatmap + top pairs; flat-price tickers shown n/a |
| `views/Trades.tsx` | `/trades` | Per-portfolio ledger + record-a-trade form (the only write screen); 4xx messages shown inline |
| `views/Positions.tsx` | `/portfolios/{name}` + `/assets` | Per-portfolio; edit quantity and cost per share in place, delete (second click), add a position (asks for name/type/sector when the ticker is new). Changes the position only: no trade is recorded |
| `views/SecurityMaster.tsx` | `/assets` | Global (works under All); search, edit a row (name, type, currency, sector, income rate, payment frequency, CUSIP, ISIN, EDGAR id for ETF/Fund; a cleared field is sent as `""`), add an asset. No delete. Income rate unit shown by type |
| `views/FundHoldings.tsx` | `/fund-holdings` | Global; ETFs and funds with the snapshot in use, last refresh and message. Refresh per fund or all (one request at a time; summary "3 updated, 24 unchanged, …" with failures listed; disabled with a card when the server has no `EDGAR_IDENTITY`). Click a fund for its snapshots (Delete needs a second click), paged holdings (100 per page, searchable) and **Upload vendor CSV** (as-of date, no future dates). Ambiguous ISINs listed under the table. Funds table has a **% priced** column and a summary line ("N of M underlyings priced", last update, and the `invest-monitor underlyings update` hint when none are priced). Holdings rows show Symbol, source tag and priced mark; rows with an underlying key can **Set symbol** (inline input, Save/Cancel, server error shown in the row) and manual ones **Clear** (`PUT /fund-holdings/underlyings/{key}/symbol`) |
| `views/Portfolios.tsx` | `/portfolios` | Global; every portfolio (empty ones too) with position count and cost, create, delete behind a typed-name confirmation that lists what is removed. A create or delete updates the screen's own list from the response and refetches the sidebar list; deleting the current scope falls back to All, judged against where you are when the delete finishes. Also holds **Import from CSV**: pick a file, name defaults to the file's; the first request sends `replace_existing: false`, and only a 409 for an exact existing name opens the "Replace?" confirmation (shows the stored position count; trades and group memberships are kept). The server checks the whole file first, so a 400 lists rows and nothing is written. `CostBasis` is the *total* for the position |
| `views/Groups.tsx` | `/groups` | Global; create (name, description), and a card per group with description, a checkbox per portfolio, Save (members, then description) and Delete (second click; portfolios are untouched). A name already listed is refused in the form so a blank description can't overwrite the stored one; a case look-alike is the server's 409 |

Routing is the URL hash, handled by `useHashRoute` in `App.tsx` — so
screens are deep-linkable and Back works. There is no router library. The
hash carries the scope as well as the view (`#risk?portfolio=SCHAB`), so a
scoped screen is as linkable as an unscoped one.

## Scope

The rail's **Scope** picks one portfolio, one group (listed under
**Groups**), or All. The route holds `portfolio` and `group`, at most one
set; All is both `null`, which means neither param is sent and the API
serves every account — so the unscoped request is byte-identical to the one
that existed before scoping. The hash carries one of them
(`#risk?group=Taxable`); a link carrying both is read as the portfolio.
Every view takes `portfolio` and `group` (`string | null`) and the aggregate
views pass both to their fetcher. Per-portfolio views (Attribution,
Correlation, Stress, Trades, Positions) see `portfolio === null` under a
group and show `NeedsPortfolio`. Under a group, `!portfolio` is true, so the
by-account breakdowns stay visible, which is what you want for several
accounts. A dataset switch, or deleting the scoped group on the Groups
screen (`onChanged` in `Groups.tsx`), resets to All; any group change
refetches the rail.

Portfolios with no positions are left out of the selector, and so are
groups with no non-empty member. The live dataset
has six empty portfolios, and scoping to one shows $0 on the Dashboard and a 400 on the
other three screens. A direct link to one still resolves — the filter only
decides what the rail offers.

## Dataset

The rail's **Dataset** switches between `data` (Live) and `data_demo` (Demo) by
changing the `X-Data-Dir` header; switching never writes. Under Demo the rail
offers **Reset demo data** (`POST /demo/reset`), behind an inline confirmation
that names what goes: everything in `data_demo/` except the sector betas, so
the demo portfolios, anything added (portfolios, trades, groups), saved agent
reports and summaries, and production job settings and run history. With no
portfolios at all it reads **Set up demo data** and skips the confirmation
(groups or reports left in an otherwise empty demo go without asking). A
symlinked `data_demo` is refused by the server.
`resetDemo()` sends no data dir and the server ignores one, so it can't reach
the live dataset. Afterwards the scope goes to All, the rail is refetched, and
every screen remounts (a `Fragment` keyed by a reset counter wraps the views).

## Things that will bite you

- **Every FastAPI router prefix must be listed in `vite.config.ts`.** A
  missing prefix falls through to Vite and the view shows "the API isn't
  responding" while the server is perfectly healthy. This has already
  happened twice; the list is commented for that reason.
- **Colours come from CSS custom properties, read at render time** via
  `cssVar()` in `lib.ts`. Charts are hand-built SVG, so they can't inherit
  colour — they read the token. `useThemeTick()` forces a re-render when the
  theme changes; without it charts keep the previous theme's palette.
- **Colour follows the entity, never its rank.** `colorForType()` maps a
  fixed slot per asset type, so re-sorting a donut by size never repaints a
  series. Don't index a palette array by position in a sorted list.
- **The categorical palette is validated, not chosen by eye.** Light and
  dark each have their own steps (dark is re-stepped against the dark
  surface, not an inverted flip) and both pass the six-checks validator in
  the `dataviz` skill — lightness band, chroma floor, CVD separation,
  normal-vision floor, contrast. Two blues adjacent in the order failed;
  that's why there's a rose. Re-run the validator before changing any of the
  `--c1`…`--c5` tokens.
- **Three views degenerate under a scope, and handle it.** Grouping by
  account is meaningless when every holding shares one: the Dashboard and
  Income by-account donuts are hidden, and Holdings forces asset-type
  grouping and drops the toggle. `.cols` is `auto-fit`, so the surviving
  card widens by itself — don't add a width override.
- **A non-zero `ApiError.status` is not "the API is down."** Scoping made
  404 (no such portfolio) and 400 (real but empty) reachable on every
  screen, so the "start it with `invest-monitor serve`" hint renders only
  when `status === 0`. Keep that guard when editing an error card.
- **Build every URL path segment with `seg()` in `api.ts`, never a bare
  `encodeURIComponent`.** It leaves `.` alone, and a browser resolves `.` and
  `..` before sending, so `DELETE /portfolios/P/positions/..` reaches the server
  as `DELETE /portfolios/P` and removes the whole portfolio (`%2e%2e` resolves
  the same way). `seg()` refuses them, the server refuses dot-only tickers and
  portfolio names, and `tests/test_web_api_paths.py` fails on a stray
  `encodeURIComponent`. Helpers that use `seg()` are `async` so the refusal is a
  rejected promise, not a synchronous throw out of a click handler.
- **`erasableSyntaxOnly` is on.** No constructor parameter properties
  (`constructor(readonly x: number)`), and React 19 has no global `JSX`
  namespace — import `ReactNode` instead of writing `JSX.Element`.

## Conventions

- Numbers use `.num` (`tabular-nums`); money goes through `usd()` or
  `compact()` in `lib.ts`, which put the sign outside the currency symbol
  (`-$315`, never `$-315`).
- Every view handles three states explicitly: error (with the command to
  start the API), loading skeleton, and loaded. `ApiError.status === 0`
  means the fetch never reached the server.
- Wide content scrolls in its own `.tablescroll`; the page body never
  scrolls sideways.
- Uncertainty is shown, not hidden. Where a number rests on incomplete data
  the view says so inline — the constant-holdings caveat on the Dashboard
  series, coverage badges on Exposure, excluded price points on Risk, the
  "paying nothing" card on Income. Don't quietly drop these when editing.
