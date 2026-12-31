# Streamlit to Rayfin app: parity checklist

Rows come from the spec's "Screen inventory to deliver". Status after plan 2f
(2026-12-29). `plan N` says which later plan owns the work.

## Verified in plan 2h-b (underlying symbols and prices)

Run against **scratch copies** of `data/` and `data_demo/` (the demo copy freshly seeded with the new code; API started from the scratch folder; headless Chromium). The real `data/` and `data_demo/` were checksummed (sha256 of every file) before and after and did not change. The scratch `data/` predated plan 2h-a, so an EDGAR refresh ran first (`refresh_fund_holdings`): 27 funds refreshed, GLDM and BASMX `not_found`, IQMM `not_found` (look-through child), `filled_identifiers` BABA, BLK, GME, NIO; PRU's ISIN was not filled because two ISINs claim it (listed as ambiguous).

- Sync: 13,043 keys (3,788 `holding`, 7 `direct`, the rest pending OpenFIGI). `invest-monitor underlyings update --minutes 12` spent the whole window mapping: 2,836 mapped, 104 unmapped, 6,229 remaining, 0 prices downloaded (no OpenFIGI key: 10 ids per request, 2.4 s apart, about 250 keys a minute). Mapping finished on the fifth run: 8,996 keys by `openfigi`, 251 `none` (79 have neither ISIN nor CUSIP).
- Resume: a 3-minute rerun mapped 735 and left 5,489 remaining (6,229 before); nothing already mapped was requested again. `timeout -s INT 60` stopped a run ("Aborted!"); the files read afterwards (13,043 rows) and the next run continued from 7,604 mapped, not from the start. No stale lock blocked a following run.
- Prices: Yahoo answers `YFRateLimitError` after about 1,000 to 1,400 symbols per run and then keeps refusing for roughly 25 minutes; the run stops cleanly (`prices.rate_limited: True`) and the next one resumes (1,062, then 1,378, then 596 downloaded; priced 3,042 of 13,043 at the end). `prices.fx` stayed empty: FX codes are collected after the symbol batches, which never finished. Symbols are downloaded in alphabetical order, so digits come first and US tickers last: VTI shows 0.3% priced, not above 90%, and 7203.T, NESN.SW and SHEL.L were still pending. Spot-checks: 0700.HK (1,390 closes) and 005930.KS (1,380) stored; 7203.T, NESN.SW, SHEL.L, BRK-B and 3443.TW returned closes in a direct yfinance call (not stored yet); BRK-B is not an underlying in these holdings (they carry `BRKB`, pending).
- Exchange codes: OpenFIGI answers Taiwanese listings as `TT (Taiwan Stock Exchange)` and `TT (Taipei Stock Exchange)`, which were not in the table: 773 Taiwan-ISIN keys (plus 41 Cayman ISINs with a Taiwan listing) came back `none`. Added both (`.TW`, `.TWO`) and `KK` (Kuwait, `.KW`; 38 keys; KFH.KW and ZAIN.KW have closes). After the fix, 847 of 852 reset keys mapped. Not added: `UH`/`DH` (Abu Dhabi, Dubai: 39 AE keys; Yahoo has no suffix for them) and Russian ISINs (18 keys, below the threshold). US and French ISINs that came back `none` had no OpenFIGI data at all.
- Direct flip (found in the final review, fixed): a `direct` row whose symbol came from OpenFIGI (non-US ISIN, held asset without an ISIN: BABA, NIO, PRU) was re-initialised on every sync, lost its symbol, went back to OpenFIGI and came back direct on the next sync, so `sync.direct` alternated 7 and 8. A direct row now keeps its symbol while its ISIN or current symbol still matches a held asset. The other final-review fixes: FX before symbols, symbols by exposure × staleness (no longer alphabetical), split/dividend splice of adjusted closes, and the CLI waiting out rate limits.
- Browser, demo: DMND and FRTS show 85% priced and "4 of 5 underlyings priced"; FRTS lists ZENO as `manual` with the priced mark and Nimbus Overseas with no symbol (`pending`). Setting Nimbus to `NMBS.L` shows `manual` and not priced; Clear returns it to "—". `a b` shows "Symbol must be 1–24 characters: letters, digits, . - = ^" inline (the one console 400 is that request). No page errors and no horizontal overflow at 400 px on the demo or live dataset.

## Verified in plan 2h-a (identifiers, fund holdings)

Run against **scratch copies** of `data/` and `data_demo/` (the API started from a temp working directory; the demo copy freshly seeded with the new code) in headless Chromium. The real `data/` and `data_demo/` were checksummed before and after and did not change.

- Live fetch (`POST /fund-holdings/refresh {}`): 27 funds `refreshed` with as-of dates 2026-08-31 to 2026-10-31 (VTI, VOO and the rest; VCIT is not held in this dataset); GLDM and BASMX `not_found`; `filled_identifiers` BABA, BLK, GME, NIO. A second call: all 27 `unchanged`.
- Security master: a bad ISIN check digit shows the server's message ("isin: Value error, ISIN US0378331004 has a wrong check digit"); a good one saves; clearing it saves.
- EDGAR id input appears only on ETF and Fund rows.
- Fund holdings under Demo lists DMND, EMRD, FRTS and GRNT with `csv` snapshots; DMND shows ACME and the ISIN-only row.
- A vendor CSV uploaded for EMRD dated today becomes the snapshot in use; deleting it (second click) returns to the seeded snapshot.
- API started with an empty `EDGAR_IDENTITY`: the identity card shows and every Refresh button is disabled.
- API unreachable: the "Can't load fund holdings" card; no horizontal overflow at 400 px; no page errors in any run.
- Live copy: Refresh all shows "0 updated, 27 unchanged, 2 not on EDGAR, 0 failed"; VTI's holdings page shows 3,534 total and searching "nvidia" finds NVDA; a double-click on Refresh sends one request; the ambiguous list renders (PRU: two ISINs).

Issue found and fixed: two overlapping `POST /fund-holdings/refresh` requests (a script was killed mid-request, then a second refresh started) left `fund_holdings_refresh.parquet` unreadable ("Couldn't deserialize thrift"); every later `GET /fund-holdings` was a 500 until the file was replaced. Refreshes are now serialised across processes by a lock file (a second one gets "A fund holdings refresh is already running..." as a 400), and the holdings files are written atomically.

A demo seeded before this branch has no fund holdings until "Reset demo data".

## Verified in plan 2 (Trades)

Run in headless Chromium against a **scratch copy of the demo dataset** (the API
started from a temp working directory, so the app's "Live" button wrote to the
copy). The real `data/` and the tracked `data_demo/` were checksummed before and
after and did not change.

- Unscoped shows the "Pick a portfolio" card; an empty ledger shows "No trades yet".
- A lowercase ticker (`tstx`) is recorded as `TSTX`, added to the security master as a Stock, and a second `TsTx` buy lands on the same position.
- Amounts show cents and the date shows the date entered (`Dec 27, 2026`). The first run caught two defects: the shared `usd()` rounded `$12.50` to `$13`, and `new Date('YYYY-MM-DD')` showed the previous day west of Greenwich. Trades uses its own formatters.
- An oversell returns 400 and shows "cannot sell 100 TSTX: only 5 held at that point"; the ledger is unchanged.
- A bad ticker is caught in the form and sends no request. A replayed FastAPI 422 body shows `ticker: String should match pattern ...`, not `[object Object]`.
- A partial sell is accepted and the latest same-day entry is listed first. Resulting position: 1 share at 15.50, as expected from 5 at 15.50.
- No horizontal page overflow at 400 px; no page errors.

Behaviour changes to `POST /trades` (also in the plan): back-dated trades are applied in date order; an oversell, or a back-dated trade over an opening balance, is refused with a 400; tickers are upper-cased; unknown tickers are added as a Stock.

Not covered here: correcting or deleting a trade (needs a new router around the Data Agent's staged changes), fees and currency (the ledger has neither), and cash movement on a trade (none).

## Verified in plan 1

Run against the live dataset in headless Chromium, with the app served by
`rayfin-local` and FastAPI on :8000.

- All ten screens load, unscoped and scoped to SCHAB, at 1280 px and 400 px. No error cards, no page errors, no horizontal page overflow. The "Pick a portfolio" prompt shows on Attribution, Correlation and Stress when unscoped.
- The scope list shows exactly the five non-empty portfolios.
- Switching Live to Demo while scoped to SCHAB resets the scope and shows no error.
- Correlation on SCHAB: 1,089 cells, `CASH_SCHWAB` and `TSY_475_20431115` shown as n/a (128 cells) and named in the note.
- Performance "Return by holding": Top 10, Bottom 10 and All change the rows and the heading.
- Headline numbers against the Streamlit multi-portfolio dashboard, all portfolios:

| Number | Streamlit | New app |
|---|---|---|
| Current value | $1,509,645.07 | $1,509,645.07 |
| Total cost | $1,143,955.87 | $1,143,955.87 |
| Unrealised P&L | $365,689.20 | $365,689.20 |
| Monthly income | $3,355.73 | $3,355.73 |
| Portfolio yield | 2.67% | 2.67% |
| Annual income | $40,268.80 | $40,268.76 (4 cents; rounding) |

## Differences found (decided: the new service method is the reference)

The numbers below were measured by the whole-branch reviewer, not by me. I had wrongly recorded that
Streamlit shows VaR only in charts; it also shows volatility and VaR as metric tiles (`src/app.py:2720-2722`),
and the plan said to stop on a disagreement.

| Portfolio | Streamlit VaR 95% | New app VaR 95% | Streamlit volatility | New app volatility |
|---|---|---|---|---|
| SCHAB | -0.967% | -1.055% | 10.68% | 10.66% |
| PRU401K | -1.249% | -1.423% | 155.3% | 14.6% |
| ESPP | -2.083% | -2.370% | 90.1% | 23.9% |

Cause: Streamlit's `ReportingEngine` weights by cost basis and does not filter suspect prices. The service behind
the new screen (`src/services/risk.py`) weights by market value and masks suspect price points. The new figures
look more credible (155% volatility is not real). **Decided:** `src/services/risk.py`'s method is the reference;
Streamlit's figures are the outlier. SCHAB total return was not compared with Streamlit.

## Known issues carried over from the abandoned branch

- Risk, Performance and Projection show a 400 error card for portfolios whose holdings never change in price
  (live `MARCUS` and `ADIHSA`, demo `Demo Cash & CDs`). The message tells you to collect prices, which won't help.
- Stress can show one portfolio's result under another's scope if you switch scope while a run is in flight, and a
  failed run's error card stays across scope changes.
- The dataset (live/demo) is not in the URL hash, so Back after a dataset switch can restore a scope that doesn't
  exist in the other dataset.
- The Correlation note naming n/a tickers is hidden below 600 px with the grid.
- The Dashboard snapshot files any asset type outside Cash, Bond, Fund, ETF and Stock as Stock, so the demo's two CDs
  ($80,000) show as Stock on the Dashboard and Holdings. The Retirement screen reads the real type and is not affected.

## Not verified

- Firefox and Safari: only Chromium was used.
- Every portfolio: screens were swept for SCHAB and All only.

## Verified in plan 2g (Retirement screen)

Run in headless Chromium against a scratch folder holding copies of the demo; `data/` and `data_demo/` checksummed
unchanged. 12 of 12:

1. Loads under All: four headline cards, the band chart, and spending defaulted to a 4% before-tax withdrawal of the
   scope's value after a 15% tax, rounded to $1,000.
2. Tripling spending lowers survival (95% → 9%).
3. Before tax switches the plan line from "Withdraws … before tax" to "Leaves … after tax".
4. Retire in 0: retirement is this year, no mid-chart marker.
5. The 1970s Stagflation preset sets the Stock return to 5.9.
6. Editing a correlation cell sets its mirror.
7. Deterministic with three periods and a −10% stretch over years 16–20: one line, no spending table.
8. Changing the retirement length keeps the period boundaries (the bad stretch stays at 16–20) and only moves the
   last period's end; a horizon shorter than the boundaries re-splits evenly without an error.
9. "Show in today's dollars" shrinks the value at retirement.
10. Scoped to Demo Cash & CDs, the starting value includes the $80,000 of CDs.
11. No sideways overflow at 400 px; no page errors.

Server timing on the live data: 10,000 runs × 80 years 0.75 s; the default 2,000 × 45 0.21 s.

## Verified in plan 2f (demo reset)

Run in headless Chromium against a scratch folder holding copies of the demo as both `data` and `data_demo`.
`data/` and `data_demo/` were checksummed before and after and did not change. 22 checks, passing on two runs:

- Live shows no demo button. Under Demo, "Reset demo data" opens a confirmation naming what goes; Cancel closes it
  and nothing is posted.
- With a group added and selected, Reset sends one `POST /demo/reset` with `{"confirm":true}`; the scope goes to All,
  the group leaves the rail, the three demo portfolios are listed, Attribution on Demo Brokerage draws, and the
  scratch `data` is untouched.
- With every demo portfolio deleted the button reads "Set up demo data" and rebuilds in one click, no confirmation.
- Unreachable API: "isn't responding … invest-monitor serve", button usable again; a 500 shows the server's message;
  switching dataset clears it. No overflow at 400 px; no page errors.

Found and fixed in the final review: a `data_demo` that is a symbolic link (to `data`, say) would have had its target
emptied by any reset path; `reset()` and the endpoint now refuse it, and links inside the folder are removed without
being followed. A seed whose metrics step failed is finished by the next seed. The confirmation now names everything
that goes (agent reports and summaries, job settings too).

Security review (automated, after the rail commit), all fixed with tests: the endpoint needed a JSON body (an empty
POST could be sent by any web page), the data-dir allowlist now applies to `data_demo`, the endpoint is rate-limited,
and resets don't overlap. **Not fixed, pre-existing:** `POST /production/run-due` and
`POST /production/jobs/{name}/run` also take no body, so a web page could trigger them the same way.

**Test suite against a freshly seeded demo** (scratch copy of the code, demo seeded into an empty folder with the
sector betas copied in): one test fails that passes on today's demo, `tests/services/test_performance.py::
test_start_trims_the_window`. Seeded prices start two years before the seed day (2025-01-23 when run on
2026-12-29), so the test's fixed start of 2025-01-01 trims nothing. The suite still reads the real `data_demo/`, so
a reset from the app changes what it sees.

## Verified in plan 2e (benchmarks on Attribution, Prices screen)

Run in headless Chromium against **scratch copies of the demo dataset** used as both Live and Demo, with the live
`VTI` and `TLT` price files copied in so benchmarks had partial data, and Demo Brokerage's metrics cut at Oct 1 in
the copy to get a period with no history. `data/` and `data_demo/` were checksummed before and after and did not
change. 24 checks, all passing on two consecutive runs:

- Prices under All: the five largest tickers start picked; the three charts draw; unpicking removes a line; Scale to 100 off shows `$` ticks; 1M sends a start and All none. Under Demo Retirement the options are its three tickers. Picking only `USD_DEMO` shows "No stored prices".
- Attribution on Demo Retirement: picking 60/40 Classic draws one dashed line, a row "1 of 2" and the warning "Built from VTI only; BND has no prices and counts as 0%"; the `vs 60/40 Classic` stat appears. Under All the benchmark requests start at the portfolio's first day (2024-06-05). Larry Portfolio shows "No prices for any of its tickers" and no line. 1Y keeps the table.
- A period with no metrics (1M on the cut copy) shows "No recorded history … in 1M", and the period buttons stay available to leave it.
- No horizontal overflow at 400 px on Prices and Attribution; no page errors.

Found and fixed during the run: under All the benchmark was requested without a start, so it covered VTI from 2021
against a portfolio window from 2024, and "vs 60/40" compared different periods (-66.93%).

Found and fixed in the final review: with a period picked, the attribution headline return and max drawdown were the
stored since-inception values (Demo Retirement over half its history: -21.71% shown, -24.64% for the window), so
"vs benchmark" compared different periods; benchmarks ran to their latest price rather than the portfolio's last
metrics day; and a proxy whose file had no price in the window was described as counting 0% when the maths leaves it
out.

**Data finding (not changed):** a benchmark proxy with no price file is filled by `Database.get_historical_prices`
with a constant 1.0, so it counts as a 0% return at its full weight. `src/benchmarks.py`'s docstring says weights are
renormalised over the proxies with data, which only holds for gaps inside existing files. On the live data only VTI,
TLT and VTV of the 13 proxies have prices; `invest-monitor benchmarks fetch` fills the rest.

## Verified in plan 2d (group scope)

Run in headless Chromium against a **scratch copy of the demo dataset** (API started from a temp working
directory; "Live" was a second scratch copy). `data/` and `data_demo/` were checksummed (name, size, mtime)
before and after and did not change. 40 checks, all passing:

- A group created and given members on the Groups screen appears under **Groups** in the rail without a reload; a group with no members does not.
- Scoped to `Taxable & Co 100% #1?` (Demo Brokerage + Demo Cash & CDs): Dashboard, Holdings, Exposure, Risk, Projection, Income and Performance each send `?group=`, get a 200 and show no error card; the chip reads `Group: Taxable & Co 100% #1? (2)`. The Dashboard total equals the two portfolios' totals added; Holdings lists only their accounts.
- Attribution, Correlation, Stress, Trades and Positions show "Pick a portfolio".
- A `#risk?group=…` link opens scoped. A hand-edited link with both `portfolio=` and `group=` opens as the portfolio, and the next navigation writes only `portfolio=`.
- Switching dataset resets a group scope to All. Deleting the scoped group on the Groups screen resets to All and removes it from the rail.
- No horizontal overflow at 400 px on Dashboard, Holdings and Groups; no page errors.

API side: `?group=` on `/dashboard`, `/exposure`, `/risk`, `/income`, `/performance`; an unknown group is a 404, a group together with a portfolio is a 400, and an empty group is a 200 with zeroes on `/dashboard` and a 400 on the others (as for an empty portfolio).

## Verified in plan 2c (CSV import, groups)

Run in headless Chromium against a **scratch copy of the demo dataset** (API started from a temp working
directory). `data/` and `data_demo/` were checksummed (name, size, mtime) before and after and did not change.
27 checks, all passing:

- Import: the name defaults to the file's; a double-click on Import sends one request; the portfolio is listed and appears in the sidebar; `0700` keeps its leading zero; a CostBasis total becomes a per-share cost.
- A bad file shows rows 3 and 4 and writes nothing (portfolio and security-master counts unchanged).
- An existing name opens the replace dialog with the stored count; Cancel changes nothing; Replace applies. A case look-alike shows the server's message with the stored spelling and no dialog. `a/b` is caught before any request.
- Groups: create `Taxable & Co 100% #1?` and see it in the API; tick members and save; edit the description and save (members kept); Save is disabled when nothing changed; clear the members. `..` is refused with no request; an already-listed name points to its card and leaves the description alone; a look-alike gets the server's 409.
- Deleting a portfolio removes it from its group. Delete group needs a second click, sends one request, and leaves the portfolios alone.
- No horizontal overflow at 400 px on Portfolios and Groups; no page errors.

Not changed: the dashboard's group filter and combined view (still todo, needs an API that takes a group).

## Verified in plan 2b (positions, security master, portfolios)

Run in headless Chromium against a **scratch copy of the demo dataset** (the API
started from a temp working directory, so the app's "Live" button wrote to the
copy). The real `data/` and the tracked `data_demo/` were checksummed (name, mtime,
size) before and after and did not change. 49 checks, all passing:

- Create `A&B 100% #1?`; it is listed with 0 positions and a link to add some. `a/b` and `..` are refused with a readable message; a duplicate is a 409 message.
- The hash route `#positions?portfolio=A%26B+100%25+%231%3F` scopes to it; it shows "No positions".
- An unknown ticker reveals name, type and sector fields; leaving the name blank is refused; filling them creates the asset in the security master. A known ticker asks for none of that.
- Adding a known ticker twice blends the cost (10 @ 100 + 10 @ 200 = 20 @ 150), and a lower-case ticker lands on the same row.
- Save is disabled until a row changes. Quantity 0 shows "Quantity must be greater than zero" and changes nothing. A double-click on Save sends exactly one PATCH.
- Delete needs a second click; the asset stays in the security master.
- Security master: search narrows the list, an income-rate and frequency edit saves and leaves name and sector alone, there is no delete control. A later position add and edit left the asset row byte-identical, and so did the known asset the session started with.
- Delete portfolio: the confirmation lists what is removed and says it cannot be undone; the button stays disabled for no input, a wrong name and a different case, and enables on the exact name. Deleting the current scope resets it to All. The API then returns 404.
- Re-creating the same name gives an empty portfolio with no trades (a trade had been recorded before the delete), and the Trades screen shows "No trades yet".
- No horizontal page overflow at 400 px on Positions, Security master and Portfolios; no page errors.

Found and fixed along the way: a ticker or portfolio name of `..` made
`DELETE /portfolios/P/positions/..` reach the server as `DELETE /portfolios/P` (a
browser resolves the dots in the URL), which would have deleted the whole portfolio.
Dot-only tickers and portfolio names are now refused by the server, CSV import
refuses unsafe tickers before writing, and the client builds every path segment
with `seg()`.

Known gaps in plan 2b: the sidebar does not refetch after a position add or delete on
the Positions screen (only after a portfolio create or delete), so adding the first
position to an empty portfolio shows it in the sidebar after a reload.

## Checklist

| Feature | Streamlit | New app | Status |
|---|---|---|---|
| Dataset switch (live/demo) | app.py:441-471 | rail "Dataset" | ported, verified (plan 2f): "Reset demo data" under Demo with a confirmation, "Set up demo data" when the demo has no portfolios. **Behaviour changes:** seeding now calculates the daily metrics (Streamlit, CLI and app), a reset keeps the stored sector betas, and switching to Demo never seeds (Streamlit seeds on switch) |
| Open saved portfolio | 480-487 | rail "Scope" | ported, verified |
| Import portfolio from CSV | 489-499 | `views/Portfolios.tsx` | ported, verified (plan 2c); **behaviour changes:** the whole file is validated first (row-numbered 400, nothing written), a repeated ticker, zero or negative quantity, a negative cost and a header-only file are refused, a blank Sector or Currency keeps the stored value, and the app asks before replacing an existing portfolio (the CLI and Streamlit still replace without asking) |
| New empty portfolio | 501-520 | `views/Portfolios.tsx` | ported, verified (plan 2b); a name with `/` or `\`, or `.`/`..`, or over 64 characters, is refused |
| Groups: create, members, delete | 522-588 | `views/Groups.tsx` | ported, verified (plan 2c); group names now follow the portfolio-name rules, and a case look-alike is refused |
| Refresh metrics | 590-611 | none | todo (plan 3; API exists) |
| Collect prices | 623-637 | none | todo (plan 3; API exists) |
| Delete portfolio | 639-648 | `views/Portfolios.tsx` | ported, verified (plan 2b); **behaviour change:** it also deletes the portfolio's trades, group memberships, daily metrics and attribution, behind a typed-name confirmation |
| Group filter and combined view | 661-799 | rail "Scope" → Groups | ported, verified (plan 2d); **behaviour change:** a group is a scope like a portfolio, on every aggregate screen (Dashboard, Holdings, Exposure, Risk, Projection, Income, Performance), not only the dashboard. There is no "combined" toggle: a group scope already adds its members up. Attribution, Correlation, Stress, Trades and Positions show "Pick a portfolio" for a group (they would need the members merged into one portfolio) |
| Dashboard KPIs and summary | 800-989 | Dashboard | ported, verified (totals) |
| Aggregate exposure | 819-931 | Exposure | ported; look-through toggle not compared |
| Risk comparison and drawdown across portfolios | 990-1039 | Risk (single portfolio) | partial: cross-portfolio comparison todo |
| Income projection | 1040-1150 | Income | ported, verified |
| Performance attribution | 1151-1382 | Attribution | ported, verified (plan 2e): period picker, benchmark overlays (dashed), benchmark stats, vs first benchmark. **Behaviour change:** a benchmark missing some of its tickers' prices is flagged (no price file: counts as 0%; a file with no price in the window: left out, the others scaled up), benchmarks run from the portfolio's first to its last recorded day in the window (Streamlit used the period start and the latest benchmark price), and the headline return and max drawdown cover the chosen period (they were since inception for every period). Group scope still shows "Pick a portfolio" |
| Wealth projection (method, SWR, presets, correlation editor) | 1383-1979 | Retirement | ported, verified (plan 2g); reworked as a retirement test: contributions until a retirement date, then fixed spending in today's dollars (after or before a flat tax) instead of a % of today's value from year 1; one pool, no goal, no per-portfolio lines. Streamlit unchanged |
| Agent chat: Risk, Wealth, Research, PM, CIO | 1980-2138 | none | todo (plan 3) |
| Load past context; save summary; clear | 1995-2100 | none | todo (plan 3) |
| Production: jobs, run due, enable, run one | 2158-2265 | none | todo (plan 3) |
| Schedule with systemd | 2269-2327 | none | todo (plan 3; needs API and confirm dialog) |
| Production: recent runs, issues | 2331-2376 | none | todo (plan 3) |
| Overview tab (holdings, group memberships) | 2402-2538 | Holdings | partial: group memberships todo |
| Price History tab | 2539-2604 | `views/Prices.tsx` | ported, verified (plan 2e): tickers from the scope (portfolio, group or All), price (scaled to 100 or $), cumulative and daily returns as lines, periods 1M-All. Daily returns are lines, not Streamlit's overlaid bars |
| Exposure tab | 2605-2693 | Exposure | ported |
| Risk tab | 2694-2784 | Risk | ported; VaR and volatility differ from Streamlit (see above) |
| Sector Stress tab | 2785-2953 | Stress | ported; refresh betas todo |
| Income tab | 2954-3038 | Income | ported |
| Positions tab (edit, delete, add) | 3039-3152 | `views/Positions.tsx` | ported, verified (plan 2b); **behaviour change:** `PUT /portfolios/{name}/positions` writes positions only, and an unknown ticker is a 400 (Streamlit's Save positions only sends known tickers, so it is unaffected) |
| Security Master tab | 3153-3257 | `views/SecurityMaster.tsx` | ported, verified (plan 2b); no delete, as in Streamlit |
| Trades tab (record, history) | 3258-3374 | `views/Trades.tsx` | ported, verified (plan 2); corrections still todo |
| Look-through tab (holdings upload, profiles) | 3375-3655 | `views/FundHoldings.tsx` | partial (plans 2h-a, 2h-b): holdings from EDGAR N-PORT and vendor CSV on the Fund holdings screen; profiles refresh by job only (no manual fetch, view or delete: behaviour change); underlying symbols (OpenFIGI, manual override) and prices with % priced; look-through on Exposure and Risk in plan 2h-c |
