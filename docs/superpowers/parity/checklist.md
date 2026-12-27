# Streamlit to Rayfin app: parity checklist

Rows come from the spec's "Screen inventory to deliver". Status after plan 1
(2026-12-27). `plan N` says which later plan owns the work.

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

## Differences found (needs your decision)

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
look more credible (155% volatility is not real), but which method is the reference is your call. SCHAB total
return was not compared with Streamlit.

## Known issues carried over from the abandoned branch

- Risk, Performance and Projection show a 400 error card for portfolios whose holdings never change in price
  (live `MARCUS` and `ADIHSA`, demo `Demo Cash & CDs`). The message tells you to collect prices, which won't help.
- Stress can show one portfolio's result under another's scope if you switch scope while a run is in flight, and a
  failed run's error card stays across scope changes.
- The dataset (live/demo) is not in the URL hash, so Back after a dataset switch can restore a scope that doesn't
  exist in the other dataset.
- The Correlation note naming n/a tickers is hidden below 600 px with the grid.

## Not verified

- Firefox and Safari: only Chromium was used.
- Every portfolio: screens were swept for SCHAB and All only.

## Checklist

| Feature | Streamlit | New app | Status |
|---|---|---|---|
| Dataset switch (live/demo) | app.py:441-471 | rail "Dataset" | ported, verified (seed/reset: todo, plan 2) |
| Open saved portfolio | 480-487 | rail "Scope" | ported, verified |
| Import portfolio from CSV | 489-499 | none | todo (plan 2; API exists) |
| New empty portfolio | 501-520 | none | todo (plan 2; API exists) |
| Groups: create, members, delete | 522-588 | none | todo (plan 2; API exists) |
| Refresh metrics | 590-611 | none | todo (plan 3; API exists) |
| Collect prices | 623-637 | none | todo (plan 3; API exists) |
| Delete portfolio | 639-648 | none | todo (plan 2; API exists) |
| Group filter and combined view | 661-799 | none | todo (plan 2; needs API) |
| Dashboard KPIs and summary | 800-989 | Dashboard | ported, verified (totals) |
| Aggregate exposure | 819-931 | Exposure | ported; look-through toggle not compared |
| Risk comparison and drawdown across portfolios | 990-1039 | Risk (single portfolio) | partial: cross-portfolio comparison todo |
| Income projection | 1040-1150 | Income | ported, verified |
| Performance attribution | 1151-1382 | Attribution | ported; benchmarks todo (plan 2) |
| Wealth projection (method, SWR, presets, correlation editor) | 1383-1979 | Projection | partial: needs service extraction (plan 2) |
| Agent chat: Risk, Wealth, Research, PM, CIO | 1980-2138 | none | todo (plan 3) |
| Load past context; save summary; clear | 1995-2100 | none | todo (plan 3) |
| Production: jobs, run due, enable, run one | 2158-2265 | none | todo (plan 3) |
| Schedule with systemd | 2269-2327 | none | todo (plan 3; needs API and confirm dialog) |
| Production: recent runs, issues | 2331-2376 | none | todo (plan 3) |
| Overview tab (holdings, group memberships) | 2402-2538 | Holdings | partial: group memberships todo |
| Price History tab | 2539-2604 | Performance (rebased returns) | partial: price chart todo (plan 2) |
| Exposure tab | 2605-2693 | Exposure | ported |
| Risk tab | 2694-2784 | Risk | ported; VaR and volatility differ from Streamlit (see above) |
| Sector Stress tab | 2785-2953 | Stress | ported; refresh betas todo |
| Income tab | 2954-3038 | Income | ported |
| Positions tab (edit, delete, add) | 3039-3152 | none | todo (plan 2; add needs API) |
| Security Master tab | 3153-3257 | none | todo (plan 2; needs API) |
| Trades tab (record, history) | 3258-3374 | none | todo (plan 2; trade-recording fixes first) |
| Look-through tab (holdings upload, profiles) | 3375-3655 | none | todo (plan 2; needs API) |
