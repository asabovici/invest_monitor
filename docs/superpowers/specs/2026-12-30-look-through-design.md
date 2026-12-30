# Look-through exposure and risk — design

Status: draft 2026-12-30, awaiting approval. Plan 2 item: "Look-through tab (holdings upload, profiles)",
`src/app.py:3375-3655`, and spec `2026-12-27-rayfin-frontend-design.md` gap items 2 and 3. The conversation turned
the port into a redesign: look-through is a **mode on Exposure and Risk**, not a screen of its own.

## Intent

The user doesn't want to open look-through by itself. They want **a more comprehensive view of exposure and risk for
funds and ETFs**: when look-through is on, Exposure and Risk describe what the funds actually hold.

Their example, in their words: with a portfolio of AAPL and VTI, *"I would want AAPL's exposure in my top portfolio to
be the combined exposure and the VaR for the top line port to be calculated based on that."* So with look-through on:

- every fund is replaced by its underlying securities;
- the same security held directly and through any number of funds is **one combined position**;
- the headline risk numbers (VaR, volatility, expected shortfall, drawdown) are computed from those combined
  positions' own price histories.

They also asked that **CUSIP and ISIN become part of the security data model**.

## What exists today

- `src/services/exposure.py` already looks through funds, always, using the daily yfinance **fund profiles** (about 6
  asset-class and 11 sector weights per fund). There is no switch and nothing below sector level.
- `src/services/risk.py` computes every figure from one daily portfolio return series: the value-weighted sum of the
  holdings' returns (`_portfolio_returns`). The "Monte Carlo VaR" is a fitted normal on that series, so no covariance
  matrix is needed and the method scales to any number of positions.
- Sector stress (`ReportingEngine.compute_sector_stress`) already blends fund sector weights from the profiles.
- `fund_holdings.parquet` holds three vendor-CSV uploads (ARTY, ESGU, ICLN, May 13), which nothing but Streamlit's
  Look-through tab reads. `fund_profiles.parquet` is refreshed daily by the `refresh_fund_profiles` production job.
- The security master (`assets.parquet`) has ticker, name, asset_type, currency, sector, income_rate and
  payment_frequency. There are no identifiers.
- **Bug, to fix here:** `exposure._load_profiles` keeps only rows dated on the newest date overall, so a fund whose
  fetch failed that day silently becomes unprofiled. It should take each fund's own latest snapshot.

## What the data looks like (measured 2026-12-30 on the live data)

- **Source: SEC EDGAR Form N-PORT via `edgartools`** (`Fund(ticker).get_latest_report().investment_data()`).
  27 of the 29 funds held resolved, with full holdings, in about a minute in all.
  - GLDM: no N-PORT (a grantor trust, not a registered fund). It stays at fund level.
  - BASMX: not found by ticker; needs a fund or series id (see the security master).
- **Holdings are 2–4 months old**: reporting periods Aug 31 – Oct 31, 2026. Only quarter-end N-PORTs are public, 60
  days after the quarter.
- **Fields per holding:** name, title, LEI, CUSIP, ticker, ISIN, balance, units, value_usd, pct_value,
  payoff_profile (Long/Short), asset_category (EC equity, EP preferred, DBT debt, ABS-*, DE derivative, STIV
  short-term vehicle, OTHER…), issuer_category, currency, investment_country, is_derivative, maturity_date,
  annualized_rate (coupon).
- **Identifiers:** US equity funds have tickers on 96–99% of holdings (VTI, VOO, IWF, AVUV, USMV, ESGU…).
  International funds mostly don't (VEA 5%, IXUS 6%, ISCF 7%, CNYA 0%), but they have ISINs. Bond holdings have a
  CUSIP and ISIN and no ticker.
- **Weights sum to 98–107%** of net assets. The excess is mostly securities-lending collateral and short-term
  vehicles (ICLN 106.8%, ISCF 104.2%, ARTY 103.7%).
- **Scale:** $459k of the $1.5M book sits in funds with N-PORT data. They hold **12,624 distinct equities and 2,554
  debt securities**. The top 100 underlying names are 52% of fund equity, the top 1,000 are 81%, and the rest is a
  long tail. Five direct holdings also sit inside funds: BABA, BLK, GME, NIO, PRU.
- **Not in N-PORT:** sectors. Sector exposure keeps coming from the fund profiles.

## Goals

1. **CUSIP and ISIN on every asset** in the security master: stored, validated, editable on the Security master
   screen, accepted by CSV import, and filled in automatically where unambiguous.
2. **Fund holdings from EDGAR**, stored as dated snapshots per fund, refreshed by a production job and on demand, with
   the vendor-CSV upload kept as an override for any fund.
3. **Every underlying security priced** (the user chose this over pricing only the large names): an exchange symbol
   for each holding that can have one, and daily price history collected for all of them.
4. **A look-through switch** that changes Exposure and Risk for every scope (portfolio, group, All).
5. **Risk with look-through on:** headline figures from the combined underlying positions, plus a table of the largest
   combined positions with where each comes from and its share of the risk.
6. **Exposure with look-through on:** today's asset-class and sector views, plus largest underlying companies
   (combined), country split, and bond detail. With it off: holdings as listed.
7. A **Fund holdings** screen that replaces Streamlit's Look-through tab.

## Non-goals

- Pricing bonds, derivatives, or short-term vehicles individually. They have no usable daily price on yfinance. They
  stay in each fund's **unpriced slice** (below).
- Merging different instruments of one issuer (Alphabet's GOOGL and GOOG; Amazon's shares and its bonds) into one
  position. Combined means the same security (same ISIN).
- Look-through on Attribution, Correlation, Stress, Performance, Income or Projection. Stress already blends fund
  sectors.
- Changing the Risk, Wealth, Research, PM or CIO agents. The service takes the flag, so they can adopt it later.
- Changing Streamlit (it must keep working; see constraints).
- Paid data (Massive's ETF Global constituents, $99/month): considered and set aside by the user. The source sits
  behind an adapter so it could be added later.
- Fund-profile admin in the new app (fetch, view or delete a profile by hand). The daily job keeps profiles current.
  This is a behaviour change from Streamlit, noted in the parity checklist.

## Anti-goals

- **Quietly dropping value.** Every dollar in a fund lands either in a priced underlying or in that fund's unpriced
  slice, and the screens say how much went where.
- **Presenting stale holdings as current.** Every look-through view shows the holdings' as-of dates.
- **Making a request slow.** Risk with look-through on, on the live data, must answer in a few seconds (see
  constraints), not re-read 12,000 files per request.
- **Committing the SEC identity.** It lives in `.env`, which is gitignored.

## Approaches (for the risk method)

1. **Price every underlying security (chosen by the user).** Collect daily prices for all ~12,600 equities, mapping
   the international ones from ISIN to an exchange symbol. Only what truly can't be priced (bonds, derivatives,
   short-term vehicles, unmappable names) stays in the fund's unpriced slice. Heavier first fetch and daily upkeep.
2. Price only names above a dollar threshold (~270 names at $150, about 64% of fund equity), with the rest of each
   fund in its unpriced slice. Recommended by me as cheaper; **not chosen**.
3. Keep fund-level VaR and split it among underlyings by weight afterwards. Rejected: the VaR wouldn't come from the
   underlying assets, which is the point.

Source of holdings: **EDGAR N-PORT (chosen by the user)** over Massive (paid, ETF-only) and yfinance's top 10 (too
partial).

## The look-through model

For a scope with look-through on, as of today:

**Fund decomposition.** For each fund F in the scope with market value V_F and a holdings snapshot:

- **Funds inside funds (my call):** a holding that is itself a registered fund with an N-PORT (a feeder's master
  portfolio, an ETF held by a fund of funds) is looked through again, up to **two levels** with a cycle guard.
  Cash-management vehicles (STIV, money-market funds) are not; they stay in the unpriced slice. Holdings for such
  inner funds are fetched and stored even though the user doesn't hold them directly.
- Take the long positions that are securities (not derivatives, not cash or securities-lending collateral) and rescale
  their weights so the fund's whole value is accounted for. Report the fund as rescaled when the raw sum is off by
  more than 1%, as `exposure.py` does for profiles. The exact rules for STIV, OTHER and collateral rows are the
  builder's, under the anti-goal above.
- Each holding h gets exposure V_F × w_h, keyed by its identity: ISIN, else CUSIP, else ticker.
- A fund with no snapshot (GLDM, the demo's funds without seeded holdings, a fund whose fetch failed) is not
  decomposed. It stays as one position priced by its own history.

**Combined positions.** A direct holding joins the same key: its ISIN if set, else CUSIP, else ticker matched against
the holdings' tickers. AAPL held directly ($10k) and through VTI (6.6% of $50k = $3.3k) is one AAPL position of $13.3k.

**Priced vs unpriced.** A combined position is *priced* when it has an exchange symbol and enough stored history (the
risk service's current minimum of 30 prices). Everything else from fund F (bonds, derivatives, STIV, unmappable or
too-short names) forms **F's unpriced slice**, with exposure V_F × (unpriced weight). The slice moves with **F's own
daily return**: the assumption is that what we can't price behaves like the fund. A pure bond fund is therefore all
unpriced slice and behaves exactly as it does today.

**Missing days.** On a day a priced underlying has no return (before its listing, a halt), its exposure moves with the
return of the fund it came from (value-weighted when it comes from several). Direct-only positions keep today's
behaviour.

**Currency (my call).** Every underlying's returns are in **USD**: a non-USD symbol's prices are converted with the
daily FX rate for its trading currency, so look-through keeps the currency risk the fund actually carries. The price
job collects the needed FX histories (about 15–20 pairs from yfinance, e.g. `JPYUSD=X`) and stores a currency per
symbol. Markets that close before New York are used on their own dates without adjustment; that mismatch slightly
understates correlation with US names, and the Risk screen's method note says so.

**The series.** The portfolio's daily return is Σ exposure × return over the priced positions plus the unpriced
slices, divided by the value of what has usable history, **as today**. Holdings with no usable history of their own
(cash, CDs, an unpriced direct bond) are left out and the rest rescaled to 100%, exactly as `_portfolio_returns` does
now, so with no underlying prices the look-through figure equals the fund-level one. *(My call: the alternative,
counting cash at 0%, would change today's `/risk` numbers too and is a separate decision.)* `risk._metrics` and the projection run on it unchanged.

**What changes, and why the number differs from fund-level.** Fund-level history reflects what each fund held on each
past day. Look-through applies **today's holdings** (as of the snapshot) to the whole history, which measures the risk
of what you own now. For example, NVIDIA is 7.1% of VTI today, far more than in 2021. So the two figures can
legitimately differ, and the Risk screen shows both: the look-through figure as the headline and the fund-level figure
for comparison. (This corrects my remark in the conversation that the two would come out close.)

**Risk contribution.** For each combined position, its share of portfolio volatility: w_i × cov(r_i, r_p) / var(r_p).
It's computed from the series, so it costs no covariance matrix. The shares add up to 100% across positions and
slices (over the same covered value as the series).

## Data

### Security master: identifiers

- New nullable columns on `assets.parquet`: `cusip` (9 characters, check digit validated) and `isin` (12 characters,
  ISO 6166 check digit validated). Stored upper-case.
- New nullable `edgar_id` for ETF and Fund assets: an EDGAR series id (`S000…`) or CIK, used when the ticker doesn't
  resolve (BASMX). Shown only for ETF and Fund rows. *(My call; the alternative is name search, which is guesswork.)*
- Editable on the Security master screen with the same save rules as income rate (only changed fields are written).
  A malformed value is a 400 with a readable message.
- CSV import accepts optional `CUSIP` and `ISIN` columns. Blank keeps the stored value, as Sector does today.
- **Backfill (my call):** after a holdings refresh, an asset with no ISIN whose ticker matches exactly one distinct
  ISIN among the equity holdings with that ticker gets that ISIN and CUSIP. Ambiguous matches are left alone and
  listed on the Fund holdings screen. The user's own entries are never overwritten.
- Uniqueness: two assets may not share an ISIN (409).

### Fund holdings

- Extend `fund_holdings.parquet`, keeping its existing columns so Streamlit's tab keeps working: add `cusip`, `isin`,
  `lei`, `value_usd`, `asset_category`, `issuer_category`, `country`, `currency`, `payoff` (long/short),
  `is_derivative`, `maturity_date`, `coupon`, `source` (`edgar` | `csv`), `filing_id` (accession number). Existing
  rows get `source = csv`.
- **Streamlit isolation (my call):** `Database.get_fund_holdings` and `list_fund_holdings_dates` keep their current
  behaviour for existing callers by returning **only `source = csv` rows unless asked otherwise** (a new `sources`
  argument). Without this, Streamlit's Exposure and Overview look-through would switch all 27 funds from profile
  sectors to N-PORT rows with no sector ("Unknown"). The new services ask for both sources.
- `as_of_date` is the N-PORT reporting period (for a CSV, the date the user enters).
- **Which snapshot a fund uses:** its newest by as-of date, from either source. *(My call: a CSV newer than the
  latest N-PORT wins.)*
- Refresh: one EDGAR request chain per fund. A filing already stored (same `filing_id`) is skipped.

### Underlying securities and their symbols

- A new table (name the builder's) per distinct underlying key: ISIN, CUSIP, name, country, the **price symbol**
  (yfinance), how the symbol was found (`nport` ticker, `openfigi`, `manual`, `none`), and when it was last tried.
- **Mapping (my call): OpenFIGI** (`api.openfigi.com`, free) for holdings with an ISIN and no ticker. It maps the
  ISIN to an exchange code and ticker, which a fixed table turns into a yfinance suffix (for example `JP` → `.T`,
  `LN` → `.L`, `HK` → `.HK`). Without a key it allows about 25 requests a minute at 10 ISINs each, so the ~6,000
  unticked names take about 25 minutes once and are cached after that. An optional `OPENFIGI_API_KEY` in `.env`
  raises the limit. Only ISINs are sent. A name that maps to nothing stays unpriced and is retried at most weekly.
- US tickers from N-PORT are used as given, normalised to yfinance's form (`BRK.B` → `BRK-B`).

### Underlying prices

- Daily closes for every mapped underlying, from the same start as the stored direct-holding history (VTI's file
  starts 2021-05-10). After that, incremental.
- **Storage is the builder's choice**, under one constraint: a look-through risk request on the live data must not
  read 12,000 files. One long parquet, or a precomputed aligned-returns matrix rebuilt after each collection, would
  both do. Direct holdings keep their files in `data/prices/`. An underlying that is also held directly uses that
  file.
- The round-trip-glitch masking in `risk._daily_returns` applies to underlyings too.

### Jobs

- `refresh_fund_holdings`: **weekly** *(my call; new N-PORTs appear quarterly, and a check costs one request per
  fund)*. It also runs the identifier backfill and maps new underlyings.
- `collect_underlying_prices`: **daily**, after `collect_prices`. Batched downloads. The first run is long (expect
  tens of minutes) and must be safe to interrupt and resume.
- Both are registered like the existing jobs in `src/production.py`, so they show in Production and can run now.

### SEC identity

- `EDGAR_IDENTITY` in `.env` ("Name email", as the SEC asks). The user has given the value in conversation. It must
  not appear in any committed file, this one included. Add a placeholder line to `.env.example`. The holdings refresh refuses to run without it and says how to set it.

## API

The builder shapes these. What's needed:

- `GET /exposure` and `GET /risk` take `look_through` (bool). **Default true for `/exposure`**, which keeps today's
  behaviour, and **false for `/risk`**, which keeps today's numbers for existing clients and agents.
- Risk with look-through returns, besides today's fields: the fund-level metrics for comparison; the largest combined
  positions (key, name, symbol, combined value, % of scope, risk contribution, sources as [direct | fund ticker,
  value]); the unpriced slices per fund (value and why: bonds, derivatives, unmapped, no snapshot); the holdings'
  as-of range; and coverage (value priced vs in slices).
- **Derivative-driven funds in Exposure (my call):** a fund whose N-PORT is mainly derivatives or short exposure
  (SH; PDBC's futures; any fund whose derivative notional or short payoff exceeds half its net assets) is **not
  decomposed in Exposure**. It keeps today's profile treatment, so SH still reduces Equity and reports `short_equity`
  instead of appearing as a long Treasury holding. In Risk it is unaffected either way, because its unpriced slice
  moves with its own return. JEPI and JEPQ (mostly stocks plus equity-linked notes) are decomposed, with the notes in
  the unpriced slice.
- Exposure with look-through adds: the largest combined companies; country breakdown (from N-PORT `country`, and for
  direct holdings from the ISIN's country prefix when set, else "Unknown"); bond detail (issuer category and maturity
  buckets for fund bonds; direct Bonds by issuer type with maturity "Unknown"). With look-through off it returns
  holdings as listed: by asset type, and by sector with funds as their own "Funds" bucket.
- Fund holdings: list funds with their snapshot status; refresh one or all (rate-limited, like other long endpoints);
  upload a vendor CSV for a fund and date (the existing `Ingester.parse_fund_holdings_csv`); delete a snapshot; get
  one snapshot's rows (paged — VTI has 3,534).
- Security master: `cusip`, `isin` and `edgar_id` on read and update.

## Screens

- **The switch:** one *Look-through* toggle in the rail under Scope, kept in the URL hash (`lt=0|1`), default on. It
  applies to Exposure and Risk only. Other screens ignore it. *(My call: one switch rather than one per screen,
  because the user thinks of it as a mode.)*
- **Exposure:** on, today's asset-class and sector panels plus Largest companies (combined, with the per-source split
  on hover or expand), Countries, and Bonds (issuer type, maturity buckets). Off, holdings as listed. A line under the
  title: "Holdings as of Aug 31 – Oct 31, 2026 · $X in funds without holdings data".
- **Risk:** on, the headline figures from the look-through series, with the fund-level figures beside them ("Without
  look-through: VaR −1.06%"). A **Largest positions** table showing combined value, % of scope, risk share and
  sources. Unpriced slices are listed at the bottom with their reason. Off, exactly today's screen.
- **Fund holdings** (new, under the data screens next to Security master): every fund held in the dataset, showing
  source, as-of date, number of holdings, % priced, last refresh and last error, with *Refresh from EDGAR* per fund
  and for all. Opening a fund shows its holdings (paged and searchable), *Upload vendor CSV* (as-of date, the format
  help Streamlit shows), and *Delete snapshot* (needs a second click). It also lists the ambiguous identifier
  backfills.
- **Security master:** CUSIP and ISIN columns, plus EDGAR id for funds.

## Constraints

- Services stay framework-free, and new endpoints use the service layer and public `Database` methods (spec of
  2026-12-27, DuckDB sequencing).
- **Streamlit keeps working**: its Look-through tab reads and writes the extended `fund_holdings` table, and its
  exposure and risk keep their numbers.
- Look-through risk on the live data answers in **≤ 3 s** once prices are collected (my bar; the rate-limited `/risk`
  already treats risk as a long request).
- Network access (EDGAR, OpenFIGI, yfinance) sits behind adapters, so tests use fixtures and never reach the network.
- Before underlying prices exist (first run in progress, or never run), look-through risk still answers: every
  underlying without enough history falls back to its fund, so the figure equals fund-level. The screen says
  "N of M underlyings priced".
- **Demo:** its funds are fictional, so EDGAR has nothing for them. *(My call:)* the demo seed writes a synthetic
  holdings snapshot for its funds from the demo's own stocks (equity funds) and unpriced bond rows (bond funds), with
  `source = csv`, so look-through can be tested on the demo. Demo reset keeps working.
- The parity checklist gets the Look-through row updated, with its behaviour changes: no profile admin, holdings from
  EDGAR, and look-through as a mode.

## Left to the builder

The underlying-price storage format and caching; the exact weight-cleaning rules for collateral, STIV and OTHER rows;
the OpenFIGI exchange-to-suffix table; batching and resumability of the price job; endpoint shapes; component
layout; test strategy; and how to split this into plans. It probably wants three: (a) identifiers, the holdings ingest
and the Fund holdings screen; (b) symbol mapping and underlying prices; (c) the look-through model, the switch,
Exposure and Risk.
