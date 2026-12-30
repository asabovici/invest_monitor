import { useEffect, useState, type ReactNode } from 'react'
import {
  ApiError, fetchAttribution, fetchBenchmarkReturns, fetchBenchmarkStats, fetchBenchmarks,
  type AttributionContributor, type AttributionReport, type BenchmarkInfo,
  type BenchmarkReturns, type BenchmarkStats,
} from '../api'
import { colorForKey, cssVar, longDate, pct } from '../lib'
import { LineChart, type LineSeries } from '../components/LineChart'
import { NeedsPortfolio } from '../components/NeedsPortfolio'

/** Daily returns compound into the cumulative line the screen shows.
 *
 *  A null day is treated as flat rather than skipped, so the line stays
 *  aligned to `dates` — dropping it would shift every later point left.
 */
function cumulate(daily: (number | null)[]): (number | null)[] {
  let acc = 1
  return daily.map((r) => { acc *= 1 + (r ?? 0); return acc - 1 })
}

function ContributorTable(
  { rows, tone }: { rows: AttributionContributor[]; tone: 'up' | 'down' },
) {
  return (
    <table>
      <thead>
        <tr>
          <th>Ticker</th>
          <th className="r">Avg weight</th>
          <th className="r">Contribution</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((c) => (
          <tr key={c.ticker}>
            <td><b>{c.ticker}</b></td>
            <td className="r num sub">{(c.average_weight * 100).toFixed(1)}%</td>
            <td className={`r num ${tone}`}>{pct(c.contribution_to_return * 100)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

const PERIODS = ['1M', '3M', '6M', '1Y', 'YTD', 'All'] as const
type Period = typeof PERIODS[number]
const MONTHS: Partial<Record<Period, number>> = { '1M': 1, '3M': 3, '6M': 6, '1Y': 12 }

/** Window start, counted back from today; null for all recorded history. */
const startFor = (p: Period): string | null => {
  if (p === 'All') return null
  if (p === 'YTD') return `${new Date().getFullYear()}-01-01`
  const d = new Date()
  d.setMonth(d.getMonth() - (MONTHS[p] ?? 0))
  return d.toISOString().slice(0, 10)
}

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

interface Bench { returns: BenchmarkReturns; stats: BenchmarkStats }

const list = (xs: string[]) => xs.join(', ')
const verb = (xs: string[], one: string, many: string) => (xs.length === 1 ? one : many)

/** What is wrong with a benchmark's recipe in this window, or null when it is
 *  whole. The two kinds of gap are treated differently by the maths, so they
 *  are named differently. */
function coverageWarning(s: BenchmarkStats): string | null {
  const gaps = s.proxies_missing.length + s.proxies_left_out.length
  if (gaps === 0) return null
  if (s.proxies_used.length === 0) return 'No prices for any of its tickers in this window.'
  const parts = [`Built from ${list(s.proxies_used)} only.`]
  if (s.proxies_missing.length > 0) {
    parts.push(`${list(s.proxies_missing)} ${verb(s.proxies_missing, 'has', 'have')} no prices `
      + `and ${verb(s.proxies_missing, 'counts', 'count')} as 0%.`)
  }
  if (s.proxies_left_out.length > 0) {
    parts.push(`${list(s.proxies_left_out)} ${verb(s.proxies_left_out, 'has', 'have')} no prices `
      + 'in this window and ' + verb(s.proxies_left_out, 'is', 'are') + ' left out; the others are scaled up.')
  }
  parts.push('Run invest-monitor benchmarks fetch.')
  return parts.join(' ')
}

const fmt = (v: number | null, signed: boolean) =>
  v === null ? '—' : signed ? pct(v * 100) : `${(v * 100).toFixed(2)}%`

export function Attribution(
  { dataDir, portfolio }: { dataDir: string; portfolio: string | null },
) {
  const [period, setPeriod] = useState<Period>('All')
  const [rep, setRep] = useState<AttributionReport | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [catalogue, setCatalogue] = useState<BenchmarkInfo[]>([])
  const [picked, setPicked] = useState<string[]>([])
  const [benches, setBenches] = useState<Record<string, Bench>>({})
  const [benchError, setBenchError] = useState<ApiError | null>(null)
  const start = startFor(period)

  useEffect(() => {
    if (!portfolio) return
    let live = true
    setRep(null); setError(null)
    fetchAttribution(portfolio, dataDir, 10, start)
      .then((d) => live && setRep(d))
      .catch((e) => live && setError(asError(e)))
    return () => { live = false }
  }, [dataDir, portfolio, start])

  useEffect(() => {
    let live = true
    fetchBenchmarks().then((c) => live && setCatalogue(c)).catch(() => live && setCatalogue([]))
    return () => { live = false }
  }, [])

  // Every picked benchmark is fetched from the portfolio's first recorded day
  // in the window, so all lines start together. The requested start is not
  // enough: under All there is none (and benchmark history goes back further
  // than the metrics), and a portfolio's metrics can begin inside the window.
  const benchStart = rep?.dates[0] ?? start
  // …and they stop at its last recorded day, which can be days behind the
  // latest benchmark price when metrics haven't been refreshed.
  const benchEnd = rep?.dates.at(-1) ?? null
  const ready = rep !== null && rep.dates.length > 0
  useEffect(() => {
    if (!ready) return
    let live = true
    setBenches({}); setBenchError(null)
    Promise.all(picked.map((name) => Promise.all([
      fetchBenchmarkReturns(name, benchStart, benchEnd, dataDir),
      fetchBenchmarkStats(name, benchStart, benchEnd, dataDir),
    ]).then(([returns, stats]) => [name, { returns, stats }] as const)))
      .then((pairs) => live && setBenches(Object.fromEntries(pairs)))
      .catch((e) => live && setBenchError(asError(e)))
    return () => { live = false }
  }, [dataDir, benchStart, benchEnd, picked, ready])

  if (!portfolio) return <NeedsPortfolio what="Performance attribution" />

  const togglePick = (name: string) =>
    setPicked((p) => (p.includes(name) ? p.filter((x) => x !== name) : [...p, name]))

  // The period buttons stay on screen in every state, so a window with no
  // history can be left again.
  const toolbar = (
    <section className="card pad">
      <div className="toolbar" style={{ flexWrap: 'wrap' }}>
        <span className="sub">Period</span>
        {PERIODS.map((p) => (
          <button key={p} className="seg" aria-pressed={period === p}
                  onClick={() => setPeriod(p)}>{p}</button>
        ))}
      </div>
      <div className="toolbar" style={{ flexWrap: 'wrap' }}>
        <span className="sub">Benchmarks</span>
        {catalogue.map((b) => (
          <button key={b.name} className="seg" aria-pressed={picked.includes(b.name)}
                  title={b.description} onClick={() => togglePick(b.name)}>{b.name}</button>
        ))}
      </div>
    </section>
  )
  const withToolbar = (content: ReactNode) => <div className="stack">{toolbar}{content}</div>

  if (error) {
    return withToolbar(
      <div className="card state">
        <h2>Can’t load attribution</h2>
        <p>{error.status === 0 ? 'The API isn’t responding.' : error.message}</p>
        {error.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
        <p className="sub">
          Attribution reads pre-computed metrics. If this portfolio has never been
          refreshed, run <code>uv run invest-monitor metrics refresh</code>.
        </p>
      </div>,
    )
  }

  if (!rep) {
    return withToolbar(
      <div className="stack" aria-busy="true" aria-label="Loading attribution">
        <div className="card skeleton" style={{ height: 140 }} />
        <div className="card skeleton" style={{ height: 380 }} />
      </div>,
    )
  }

  if (rep.dates.length === 0) {
    return withToolbar(
      <div className="card state">
        <h2>No recorded history for {rep.portfolio_name}{period !== 'All' && ` in ${period}`}</h2>
        <p>Attribution runs off pre-computed daily metrics, and none are stored
           for this portfolio{period !== 'All' && ' in this period'}.</p>
        <p className="sub">
          Run <code>uv run invest-monitor metrics refresh</code>, then reload.
        </p>
      </div>,
    )
  }

  // Benchmark lines are put on the attribution dates by date: a benchmark
  // trading day the portfolio has no row for is dropped, and a portfolio day
  // the benchmark lacks is a gap.
  const benchLines: LineSeries[] = picked.flatMap((name) => {
    const b = benches[name]
    if (!b || b.returns.dates.length === 0) return []
    const byDate = new Map(b.returns.dates.map((d, i) => [d, b.returns.cumulative_returns[i]]))
    return [{
      label: `${name} (benchmark)`,
      values: rep.dates.map((d) => byDate.get(d) ?? null),
      color: colorForKey(name),
      dash: true,
    }]
  })

  const lines: LineSeries[] = [{
    label: rep.portfolio_name,
    values: cumulate(rep.daily_returns),
    color: cssVar('--marker'),
    width: 2.5,
  }, ...benchLines]

  const first = picked.length > 0 ? benches[picked[0]] : undefined
  const firstReturn = first?.stats.period_return ?? null

  return withToolbar(
    <>
      <section className="card hero">
        <div className="statrow">
          <div className="stat">
            <div className="k">Cumulative return</div>
            <div className={`v num ${rep.cumulative_return >= 0 ? 'up' : 'down'}`}>
              {pct(rep.cumulative_return * 100)}
            </div>
          </div>
          {firstReturn !== null && (
            <div className="stat sm">
              {/* Both returns come from the API; this only subtracts them. */}
              <div className="k">vs {picked[0]}</div>
              <div className={`v num ${rep.cumulative_return - firstReturn >= 0 ? 'up' : 'down'}`}>
                {pct((rep.cumulative_return - firstReturn) * 100)}
              </div>
            </div>
          )}
          <div className="stat sm">
            <div className="k">Max drawdown</div>
            <div className="v num down">{pct(rep.max_drawdown * 100)}</div>
          </div>
          <div className="stat sm">
            <div className="k">Trading days</div>
            <div className="v num">{rep.dates.length}</div>
          </div>
        </div>
        {/* The window is whatever the metrics job recorded for this
            portfolio, and it differs a lot between them — SCHAB and
            PRU401K start years apart. Saying so stops the number being
            read as "since inception" or compared across accounts. */}
        <div className="note">
          {longDate(rep.start_date)} → {longDate(rep.end_date)} for {rep.portfolio_name}.
          Other portfolios cover different windows, so these returns are not
          comparable across accounts.
        </div>
      </section>

      <section className="card pad">
        <h2 className="h2">Cumulative return</h2>
        <LineChart series={lines} dates={rep.dates} />
      </section>

      {picked.length > 0 && (
        <section className="card pad">
          <h2 className="h2">Benchmarks over the same window</h2>
          {benchError ? (
            <p role="alert" style={{ color: 'var(--neg)' }}>
              {benchError.status === 0 ? 'The API isn’t responding.' : benchError.message}
            </p>
          ) : (
            <div className="tablescroll">
              <table>
                <thead>
                  <tr>
                    <th>Benchmark</th>
                    <th className="r">Period return</th>
                    <th className="r">Annualised vol</th>
                    <th className="r">Max drawdown</th>
                    <th className="r">Proxies with prices</th>
                  </tr>
                </thead>
                <tbody>
                  {picked.map((name) => {
                    const b = benches[name]
                    if (!b) {
                      return (
                        <tr key={name} aria-busy="true">
                          <td><b>{name}</b></td><td colSpan={4} className="sub">Loading…</td>
                        </tr>
                      )
                    }
                    const warning = coverageWarning(b.stats)
                    const total = b.stats.proxies_used.length + b.stats.proxies_missing.length
                      + b.stats.proxies_left_out.length
                    return [
                      <tr key={name}>
                        <td><b>{name}</b></td>
                        <td className="r num">{fmt(b.stats.period_return, true)}</td>
                        <td className="r num sub">{fmt(b.stats.vol_annualised, false)}</td>
                        <td className="r num down">{fmt(b.stats.max_drawdown, true)}</td>
                        <td className="r num">{b.stats.proxies_used.length} of {total}</td>
                      </tr>,
                      warning && (
                        <tr key={`${name}-warn`}>
                          <td colSpan={5} className="sub" role="note">⚠ {warning}</td>
                        </tr>
                      ),
                    ]
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <div className="cols">
        <section className="card pad">
          <h2 className="h2">Top contributors</h2>
          {rep.top_contributors.length === 0 ? (
            <p className="sub">
              Nothing contributed over this window — this portfolio holds only
              cash or par instruments.
            </p>
          ) : (
            <div className="tablescroll">
              <ContributorTable rows={rep.top_contributors} tone="up" />
            </div>
          )}
        </section>
        <section className="card pad">
          <h2 className="h2">Top detractors</h2>
          {rep.top_detractors.length === 0 ? (
            <p className="sub">Nothing detracted over this window.</p>
          ) : (
            <div className="tablescroll">
              <ContributorTable rows={rep.top_detractors} tone="down" />
            </div>
          )}
        </section>
      </div>
    </>,
  )
}
