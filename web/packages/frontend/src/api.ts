/** Typed client for the invest-monitor HTTP API.
 *
 *  Paths are relative so Vite's dev proxy (and any reverse proxy in front of
 *  a built bundle) sees a single origin — no CORS config needed on the
 *  Python side.
 */

export interface Holding {
  ticker: string
  /** Display name from the security master; falls back to the ticker. */
  name: string
  account: string
  asset_type: string
  quantity: number
  price: number
  market_value: number
  cost: number
}

export interface ValueSeries {
  dates: string[]
  total: number[]
  /** Keyed by asset type, aligned index-for-index with `dates`. */
  by_type: Record<string, number[]>
}

export interface DashboardSnapshot {
  market_value: number
  cost: number
  gain: number
  /** Fixed stacking + colour order. Never re-sort this. */
  asset_type_order: string[]
  totals_by_type: Record<string, number>
  totals_by_account: Record<string, number>
  series: ValueSeries
  holdings: Holding[]
  /** Tickers with no usable price; excluded from every total. */
  unpriced: string[]
}

export class ApiError extends Error {
  // Declared explicitly rather than as a constructor parameter property,
  // which `erasableSyntaxOnly` disallows.
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

/** One URL path segment, safe to splice into a path.
 *
 *  `encodeURIComponent` is not enough: it leaves `.` alone, and a browser
 *  resolves `.` and `..` before sending, so `/portfolios/P/positions/..`
 *  would go out as `/portfolios/P` (a DELETE there removes the portfolio).
 *  Percent-encoding the dots does not help either, since URL parsers treat
 *  `%2e%2e` as `..` too. So refuse them. The server refuses such names and
 *  tickers as well; this keeps a stored one from ever being addressed. */
const seg = (value: string): string => {
  if (value === '.' || value === '..') {
    throw new ApiError(400, `“${value}” can’t be used as a name or ticker in a URL.`)
  }
  return encodeURIComponent(value)
}

async function get<T>(path: string, dataDir?: string): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      headers: dataDir ? { 'X-Data-Dir': dataDir } : {},
    })
  } catch {
    // fetch only rejects on a transport failure — almost always "API isn't running".
    throw new ApiError(0, 'Could not reach the API.')
  }
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res))
  return (await res.json()) as T
}

/** The message to show for a failed response. FastAPI sends `detail` as a
 *  string for errors the services raise, but as a list of
 *  `{loc, msg}` objects for request-validation failures (422); stringifying
 *  that list gives "[object Object]", so it is flattened to `field: message`. */
async function errorDetail(res: Response): Promise<string> {
  const fallback = `${res.status} ${res.statusText}`
  try {
    const body = await res.json()
    const d = body?.detail
    if (typeof d === 'string') return d
    if (Array.isArray(d)) {
      const parts = d.map((e) => {
        const field = Array.isArray(e?.loc) ? e.loc.filter((x: unknown) => x !== 'body').join('.') : ''
        const msg = typeof e?.msg === 'string' ? e.msg : ''
        return field && msg ? `${field}: ${msg}` : msg || field
      }).filter(Boolean)
      if (parts.length) return parts.join('; ')
    }
  } catch {
    /* non-JSON error body — keep the status line */
  }
  return fallback
}

/** Builds a query string, omitting empty values so an unscoped request
 *  stays byte-identical to the URL the API served before scoping existed. */
function qs(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') q.set(k, String(v))
  }
  const s = q.toString()
  return s ? `?${s}` : ''
}

export interface PortfolioSummary {
  name: string
  position_count: number
  /** Σ(quantity × cost_basis_per_share). Cost, not market value. */
  total_cost: number
}

/** Names for the scope selector. Deliberately the cheap listing endpoint —
 *  it reads no price files, so the rail costs nothing to populate. */
export const fetchPortfolios = (dataDir?: string) =>
  get<PortfolioSummary[]>('/portfolios', dataDir)

/** `group` scopes to a portfolio group's members; send it or `portfolio`,
 *  never both (the API answers 400). The same holds for every screen fetcher. */
export const fetchDashboard = (
  dataDir?: string, portfolio?: string | null, group?: string | null,
) => get<DashboardSnapshot>(`/dashboard${qs({ portfolio, group })}`, dataDir)

export interface Slice { label: string; value: number; weight: number }
export interface Contributor { ticker: string; name: string; value: number }
export interface Breakdown {
  slices: Slice[]
  base: number
  covered: number
  unclassified: number
  top_contributors: Record<string, Contributor[]>
}
export interface ExposureReport {
  market_value: number
  by_asset_class: Breakdown
  by_sector: Breakdown
  /** Inverse-fund equity, as a positive number; not allocatable to sectors. */
  short_equity: number
  as_of: string
  unprofiled_funds: string[]
  renormalised_funds: string[]
}

export const fetchExposure = (
  dataDir?: string, portfolio?: string | null, group?: string | null,
) => get<ExposureReport>(`/exposure${qs({ portfolio, group })}`, dataDir)

export interface RiskMetrics {
  annualised_volatility: number
  historical_var_95: number
  monte_carlo_var_95: number
  historical_var_99: number
  /** Mean return among the worst 5% of days — the loss once VaR is breached. */
  expected_shortfall_95: number
  expected_shortfall_99: number
  max_drawdown: number
  /** Fall from the running peak as at the last observation. */
  current_drawdown: number
  best_day: number
  worst_day: number
  observations: number
}
export interface ProjectionBands {
  dates: string[]
  p5: number[]; p25: number[]; p50: number[]; p75: number[]; p95: number[]
}
export interface Projection {
  years: number
  num_simulations: number
  monthly_contribution: number
  total_contributions: number
  goal_amount: number | null
  probability_of_success: number | null
  expected_value: number
  final_percentiles: Record<string, number>
  bands: ProjectionBands
  assumed_annual_return: number
  assumed_annual_volatility: number
}
export interface RiskReport {
  market_value: number
  metrics: RiskMetrics
  projection: Projection
  holdings_covered: number
  holdings_total: number
  /** Suspect price points excluded from the fit. */
  data_notes: string[]
}

export const fetchRisk = (params: {
  dataDir?: string; years: number; goal?: number; monthly: number
  portfolio?: string | null
  group?: string | null
  /** Omit to use the API default (2000). The Risk screen reads only the
   *  measured metrics, so it asks for the minimum rather than paying for
   *  paths it never draws. */
  simulations?: number
}) =>
  get<RiskReport>(
    `/risk${qs({
      years: params.years,
      monthly_contribution: params.monthly,
      goal_amount: params.goal || undefined,
      num_simulations: params.simulations,
      portfolio: params.portfolio,
      group: params.group,
    })}`,
    params.dataDir,
  )

export interface IncomeHolding {
  ticker: string; name: string; account: string; asset_type: string
  market_value: number; annual_income: number; monthly_income: number
  yield_pct: number; payment_frequency: number
}
export interface IncomeBucket {
  label: string; annual_income: number; market_value: number; yield_pct: number
}
export interface IncomeReport {
  market_value: number
  annual_income: number
  monthly_income: number
  portfolio_yield_pct: number
  by_asset_type: IncomeBucket[]
  by_account: IncomeBucket[]
  holdings: IncomeHolding[]
  non_income_value: number
  non_income_tickers: string[]
}

export const fetchIncome = (
  dataDir?: string, portfolio?: string | null, group?: string | null,
) => get<IncomeReport>(`/income${qs({ portfolio, group })}`, dataDir)

export interface TickerSeries {
  ticker: string
  asset_type: string
  market_value: number
  /** Index-for-index with `dates`; null before the ticker's first sample. */
  cumulative_return: (number | null)[]
  total_return: number
}
export interface PerformanceReport {
  dates: string[]
  series: TickerSeries[]
  portfolio_cumulative_return: (number | null)[]
  portfolio_total_return: number
  excluded: string[]
}

export interface PriceReturns {
  tickers: string[]
  dates: string[]
  /** Per ticker, index-for-index with `dates`; null where there is no sample. */
  prices: Record<string, (number | null)[]>
  daily_returns: Record<string, (number | null)[]>
  /** 0 at each ticker's first price in the window. */
  cumulative_returns: Record<string, (number | null)[]>
  /** Requested tickers with no stored price in the window. */
  missing: string[]
}

/** At most 20 tickers (the API answers 400 above that). */
export const fetchPriceReturns = (tickers: string[], start: string | null, dataDir?: string) =>
  get<PriceReturns>(`/prices/returns${qs({ tickers: tickers.join(','), start })}`, dataDir)

export const fetchPerformance = (
  dataDir?: string, portfolio?: string | null, start?: string | null,
  group?: string | null,
) => get<PerformanceReport>(`/performance${qs({ portfolio, start, group })}`, dataDir)

export interface AttributionContributor {
  ticker: string
  /** Decimal, summed over the window. */
  contribution_to_return: number
  /** Mean weight of the position over the window, as a fraction. */
  average_weight: number
}
export interface AttributionReport {
  portfolio_name: string
  start_date: string
  end_date: string
  cumulative_return: number
  max_drawdown: number
  dates: string[]
  daily_returns: (number | null)[]
  top_contributors: AttributionContributor[]
  top_detractors: AttributionContributor[]
}

/** `start` (YYYY-MM-DD) trims the window; omit it for all recorded history. */
export const fetchAttribution = async (
  portfolio: string, dataDir?: string, topN = 10, start?: string | null,
) =>
  get<AttributionReport>(
    `/reports/attribution/${seg(portfolio)}${qs({ top_n: topN, start })}`,
    dataDir,
  )

// ── Benchmarks ───────────────────────────────────────────────────────────────

export interface BenchmarkInfo {
  name: string
  description: string
  weights: Record<string, number>
}

/** Which of the recipe's tickers had prices. Either non-empty list means the
 *  numbers are not the recipe's. */
interface BenchmarkCoverage {
  proxies_used: string[]
  /** No price file: counts as a 0% return at its full weight. */
  proxies_missing: string[]
  /** A file but no price in the window: dropped, the others scaled up. */
  proxies_left_out: string[]
}

export interface BenchmarkReturns extends BenchmarkCoverage {
  name: string
  dates: string[]
  daily_returns: number[]
  /** 0 at the first date. */
  cumulative_returns: number[]
}

export interface BenchmarkStats extends BenchmarkCoverage {
  name: string
  period_return: number | null
  vol_annualised: number | null
  max_drawdown: number | null
}

export const fetchBenchmarks = () => get<BenchmarkInfo[]>('/benchmarks')

// Names such as "60/40 Classic" contain a slash; seg() encodes it and the
// route's {name:path} converter takes it back.
// `start` and `end` (inclusive) bound the window.
export const fetchBenchmarkReturns = async (
  name: string, start: string | null, end: string | null, dataDir?: string,
) => get<BenchmarkReturns>(`/benchmarks/${seg(name)}/returns${qs({ start, end })}`, dataDir)

export const fetchBenchmarkStats = async (
  name: string, start: string | null, end: string | null, dataDir?: string,
) => get<BenchmarkStats>(`/benchmarks/${seg(name)}/stats${qs({ start, end })}`, dataDir)

/** Shared by every request that is not a GET. `body` is omitted for a
 *  DELETE. A 204, or any empty body, resolves to `undefined` rather than
 *  failing in `res.json()`. */
async function send<T>(
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', path: string, body: unknown, dataDir?: string,
): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      method,
      headers: {
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(dataDir ? { 'X-Data-Dir': dataDir } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, 'Could not reach the API.')
  }
  if (!res.ok) throw new ApiError(res.status, await errorDetail(res))
  const text = res.status === 204 ? '' : await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

function post<T>(path: string, body: unknown, dataDir?: string): Promise<T> {
  return send<T>('POST', path, body, dataDir)
}

function put<T>(path: string, body: unknown, dataDir?: string): Promise<T> {
  return send<T>('PUT', path, body, dataDir)
}

function patch<T>(path: string, body: unknown, dataDir?: string): Promise<T> {
  return send<T>('PATCH', path, body, dataDir)
}

function del<T>(path: string, dataDir?: string): Promise<T> {
  return send<T>('DELETE', path, undefined, dataDir)
}

export interface StressScenarioInfo {
  scenario_id: string
  /** sector key → shock as a FRACTION (-0.55 = -55%). Unlike the row and
   *  total figures below, which are percents. */
  sector_shocks: Record<string, number>
  non_equity_shocks: Record<string, number>
}
export interface StressShockRow {
  ticker: string
  asset_type: string
  base_value: number
  /** PERCENT, not a fraction — the API sends -10.0 for -10%. */
  shock_pct: number
  new_value: number
  change_usd: number
  /** How the shock was derived: a sector hit, a fund profile, a fallback. */
  source: string
}
export interface StressTestResult {
  portfolio_name: string
  scenario_id: string | null
  base_value: number
  new_value: number
  total_change_usd: number
  /** PERCENT, like shock_pct. */
  total_change_pct: number
  rows: StressShockRow[]
}

export const fetchStressScenarios = (dataDir?: string) =>
  get<StressScenarioInfo[]>('/scenarios/stress', dataDir)

export const runStress = async (portfolio: string, scenarioId: string, dataDir?: string) =>
  post<StressTestResult>(
    `/scenarios/stress/${seg(portfolio)}`,
    { scenario_id: scenarioId },
    dataDir,
  )

export interface CorrelationReport {
  portfolio_name: string
  tickers: string[]
  matrix: Record<string, Record<string, number>>
}

export const fetchCorrelation = async (portfolio: string, dataDir?: string) =>
  get<CorrelationReport>(`/reports/correlation/${seg(portfolio)}`, dataDir)

export interface TradeRow {
  trade_id: number
  portfolio_name: string
  ticker: string
  side: 'BUY' | 'SELL'
  quantity: number
  trade_price: number
  /** ISO date, YYYY-MM-DD. */
  trade_date: string
}
export interface TradeList { trades: TradeRow[] }
export interface RecordTradeBody {
  portfolio_name: string
  ticker: string
  side: 'BUY' | 'SELL'
  quantity: number
  trade_price: number
  trade_date: string
}

export const fetchTrades = (portfolio: string, dataDir?: string) =>
  get<TradeList>(`/trades${qs({ portfolio_name: portfolio })}`, dataDir)

export const recordTrade = (body: RecordTradeBody, dataDir?: string) =>
  post<TradeList>('/trades', body, dataDir)

// ── Portfolios, positions and the security master ───────────────────────────

export interface PositionView {
  ticker: string
  asset_type: string
  name: string
  sector: string | null
  currency: string
  quantity: number
  /** Per share, never total. */
  cost_basis_per_share: number
}
export interface PortfolioDetail {
  name: string
  positions: PositionView[]
  total_cost: number
}
export interface AddPositionBody {
  ticker: string
  quantity: number
  cost_basis_per_share: number
  /** Needed (with `asset_type`) only when the ticker is not in the security master yet. */
  name?: string
  asset_type?: string
  sector?: string
  currency?: string
}
export interface UpdatePositionBody {
  quantity?: number
  cost_basis_per_share?: number
}

export const fetchPortfolioDetail = async (name: string, dataDir?: string) =>
  get<PortfolioDetail>(`/portfolios/${seg(name)}`, dataDir)

export const createPortfolio = (name: string, dataDir?: string) =>
  post<PortfolioDetail>('/portfolios', { name }, dataDir)

/** Removes the portfolio and everything recorded for it. Irreversible. */
export const deletePortfolio = async (name: string, dataDir?: string) =>
  del<void>(`/portfolios/${seg(name)}`, dataDir)

export const addPosition = async (portfolio: string, body: AddPositionBody, dataDir?: string) =>
  post<PortfolioDetail>(`/portfolios/${seg(portfolio)}/positions`, body, dataDir)

export const updatePosition = async (
  portfolio: string, ticker: string, body: UpdatePositionBody, dataDir?: string,
) =>
  patch<PortfolioDetail>(
    `/portfolios/${seg(portfolio)}/positions/${seg(ticker)}`,
    body,
    dataDir,
  )

export const deletePosition = async (portfolio: string, ticker: string, dataDir?: string) =>
  del<PortfolioDetail>(
    `/portfolios/${seg(portfolio)}/positions/${seg(ticker)}`,
    dataDir,
  )

export const ASSET_TYPES = ['Stock', 'Bond', 'ETF', 'Fund', 'Cash', 'CD', 'Crypto'] as const
export const PAYMENT_FREQUENCIES = [1, 2, 4, 12] as const

export interface AssetRow {
  ticker: string
  name: string
  asset_type: string
  currency: string
  sector: string
  /** Dollars per share per payment for Stock, ETF, Fund and Crypto; annual percent for Bond, CD and Cash. */
  income_rate: number
  payment_frequency: number
  /** Null when unset. */
  cusip: string | null
  isin: string | null
  /** SEC series/class id; only for ETF and Fund. */
  edgar_id: string | null
}
export interface AssetList { assets: AssetRow[] }
export interface CreateAssetBody {
  ticker: string
  name: string
  asset_type: string
  currency?: string
  sector?: string
  income_rate?: number
  payment_frequency?: number
  /** `""` clears on update. */
  cusip?: string
  isin?: string
  edgar_id?: string
}
export type UpdateAssetBody = Partial<Omit<CreateAssetBody, 'ticker'>>

export const fetchAssets = (dataDir?: string) => get<AssetList>('/assets', dataDir)

export const createAsset = (body: CreateAssetBody, dataDir?: string) =>
  post<AssetRow>('/assets', body, dataDir)

export const updateAsset = async (ticker: string, body: UpdateAssetBody, dataDir?: string) =>
  patch<AssetRow>(`/assets/${seg(ticker)}`, body, dataDir)

// ── CSV import and groups ───────────────────────────────────────────────────

/** The columns the importer needs. `CostBasis` is the TOTAL paid for the
 *  position, not per share (the API divides by quantity). */
export const CSV_COLUMNS = {
  required: ['Ticker', 'Name', 'Type', 'Quantity', 'CostBasis'],
  optional: ['Currency', 'Sector', 'ConstituentTickers', 'ConstituentWeights'],
} as const

/** Imports a portfolio from CSV text. With `replaceExisting: false` an
 *  existing name is a 409 and nothing is written; `true` replaces its
 *  positions (its trades are kept). The whole file is validated first, so a
 *  400 means nothing was written. */
export const importPortfolioCsv = (
  name: string, csvText: string, replaceExisting: boolean, dataDir?: string,
) =>
  post<PortfolioDetail>(
    '/portfolios/load-csv',
    { name, csv_text: csvText, replace_existing: replaceExisting },
    dataDir,
  )

export interface GroupInfo {
  name: string
  description: string
  member_count: number
  members: string[]
}

export const fetchGroups = (dataDir?: string) => get<GroupInfo[]>('/groups', dataDir)

/** Create a group, or update the description of the exact name (the server
 *  answers 409 for a name that differs only by case). */
export const saveGroup = (name: string, description: string, dataDir?: string) =>
  post<GroupInfo>('/groups', { name, description }, dataDir)

export const setGroupMembers = async (name: string, portfolios: string[], dataDir?: string) =>
  put<GroupInfo>(`/groups/${seg(name)}/members`, { portfolios }, dataDir)

/** Portfolios are not touched, only the group and its memberships. */
export const deleteGroup = async (name: string, dataDir?: string) =>
  del<void>(`/groups/${seg(name)}`, dataDir)

// ── Demo dataset ──────────────────────────────────────────────────────────

/** What a demo reset rebuilt (`POST /demo/reset`). */
export interface DemoResetResult {
  portfolios: string[]
  metric_days: number
  /** Files left in place: the sector betas, when they exist. */
  kept: string[]
}

/** Empty the demo dataset (sector betas kept) and seed it again, metrics
 *  included. Always acts on `data_demo/`: no data dir is sent, and the server
 *  ignores one anyway, so this can't reach the live dataset. The JSON body is
 *  required: it keeps cross-site pages from triggering a reset. */
export const resetDemo = () => post<DemoResetResult>('/demo/reset', { confirm: true })

// ── Retirement (wealth) projection ────────────────────────────────────────

export const WEALTH_TYPES = ['Stock', 'ETF', 'Bond', 'Fund', 'Cash', 'CD'] as const
export type WealthType = (typeof WEALTH_TYPES)[number]
export type ByType = Record<WealthType, number>

/** Assumptions per asset type, percent per year. */
export interface WealthPreset {
  name: string
  description: string
  returns_pct: ByType
  vols_pct: ByType
  correlations: Record<WealthType, ByType>
}

export interface WealthPeriod { start_year: number; end_year: number; returns_pct: ByType }

export interface WealthProjectionRequest {
  method: 'monte_carlo' | 'deterministic'
  years_to_retirement: number
  retirement_years: number
  monthly_contribution: number
  /** Yearly, in today's dollars, on `spending_basis`. */
  spending: number
  spending_basis: 'after_tax' | 'before_tax'
  tax_rate_pct: number
  inflation_pct: number
  rebalance: boolean
  num_simulations: number
  returns_pct?: ByType
  vols_pct?: ByType
  correlations?: Record<WealthType, ByType>
  periods?: WealthPeriod[]
}

export interface WealthBands { p10: number[]; p25: number[]; p50: number[]; p75: number[]; p90: number[] }

/** Nominal dollars; rates are fractions 0–1. */
export interface WealthProjection {
  years: number[]
  calendar_years: number[]
  retirement_index: number
  start_by_type: ByType
  left_out: { ticker: string; account: string; reason: string }[]
  spending: number
  spending_before_tax: number
  spending_after_tax: number
  bands: WealthBands
  survival: number
  runs_out_year_index: number | null
  runs_out_calendar_year: number | null
  value_at_retirement: number
  first_year_withdrawal: number
  first_year_rate: number | null
  milestones: ({ year_index: number; calendar_year: number } & Record<keyof WealthBands, number>)[]
  comparison: {
    fraction: number; spending: number; spending_before_tax: number; survival: number
    median_end: number; p10_end: number; median_runs_out_year_index: number | null
  }[]
  correlations_adjusted: boolean
}

export const fetchWealthPresets = () => get<WealthPreset[]>('/wealth/presets')

export const fetchWealthProjection = (
  body: WealthProjectionRequest,
  scope: { dataDir?: string; portfolio?: string | null; group?: string | null },
) => post<WealthProjection>(
  `/wealth/projection${qs({ portfolio: scope.portfolio, group: scope.group })}`, body, scope.dataDir,
)

// ── Fund holdings ───────────────────────────────────────────────────────────

export interface FundSnapshotInfo {
  as_of_date: string
  source: 'csv' | 'edgar'
  filing_id: string | null
  holdings: number
}
export interface FundStatus {
  ticker: string
  name: string
  asset_type: string
  edgar_id: string | null
  /** Newest first. */
  snapshots: FundSnapshotInfo[]
  in_use: FundSnapshotInfo | null
  last_tried_at: string | null
  last_status: 'ok' | 'unchanged' | 'not_found' | 'error' | null
  last_message: string | null
  /** A fraction (0-1) of the in-use snapshot's weight that has prices; null when unknown. */
  priced_pct: number | null
}
export interface AmbiguousIdentifier { ticker: string; isins: string[] }
export interface FundHoldingsList {
  funds: FundStatus[]
  ambiguous: AmbiguousIdentifier[]
  identity_set: boolean
  underlyings: UnderlyingCoverage
}
export interface UnderlyingCoverage {
  total: number
  mapped: number
  priced: number
  last_priced_at: string | null
}
export interface UnderlyingRow {
  key: string
  symbol: string | null
  symbol_source: string | null
  currency: string | null
  price_status: string | null
  price_count: number
}
export interface RefreshResult {
  refreshed: string[]
  unchanged: string[]
  not_found: string[]
  /** "TICKER: message" */
  failed: string[]
  filled_identifiers: string[]
}
export interface HoldingRow {
  holding_ticker: string | null
  holding_name: string
  /** A fraction (0.05 = 5%). */
  weight: number
  cusip: string | null
  isin: string | null
  country: string | null
  asset_category: string | null
  issuer_category: string | null
  value_usd: number | null
  maturity_date: string | null
  coupon: number | null
  payoff: string | null
  sector: string | null
  underlying_key: string | null
  symbol: string | null
  /** holding | openfigi | manual | direct | none | pending */
  symbol_source: string | null
  priced: boolean
}
export interface HoldingsPage {
  fund_ticker: string
  as_of_date: string
  source: string
  total: number
  offset: number
  rows: HoldingRow[]
}

export const fetchFundHoldings = (dataDir?: string) =>
  get<FundHoldingsList>('/fund-holdings', dataDir)

/** `null` refreshes every fund; the body is always sent. */
export const refreshFundHoldings = (tickers: string[] | null, dataDir?: string) =>
  post<RefreshResult>('/fund-holdings/refresh', tickers ? { tickers } : {}, dataDir)

export const uploadFundHoldingsCsv = (
  ticker: string, asOf: string, csvText: string, dataDir?: string,
) => post<FundStatus>(
  `/fund-holdings/${seg(ticker)}/csv`, { as_of_date: asOf, csv_text: csvText }, dataDir,
)

export const fetchFundHoldingsPage = (
  ticker: string,
  opts: { asOf?: string; source?: string; q?: string; offset?: number; limit?: number },
  dataDir?: string,
) => get<HoldingsPage>(
  `/fund-holdings/${seg(ticker)}/holdings${qs({
    as_of: opts.asOf, source: opts.source, q: opts.q, offset: opts.offset, limit: opts.limit,
  })}`, dataDir,
)

export const deleteFundHoldingsSnapshot = (
  ticker: string, asOf: string, source: string, dataDir?: string,
) => del<void>(
  `/fund-holdings/${seg(ticker)}/snapshots/${seg(asOf)}${qs({ source })}`, dataDir,
)

/** `null` clears a manual symbol. */
export const setUnderlyingSymbol = async (
  key: string, symbol: string | null, dataDir?: string,
) => put<UnderlyingRow>(`/fund-holdings/underlyings/${seg(key)}/symbol`, { symbol }, dataDir)
