import { useEffect, useRef, useState } from 'react'
import {
  ApiError, WEALTH_TYPES, fetchDashboard, fetchWealthPresets, fetchWealthProjection,
  type ByType, type WealthPreset, type WealthProjection, type WealthProjectionRequest, type WealthType,
} from '../api'
import { BandChart } from '../components/BandChart'
import { cssVar, usd } from '../lib'

type Scope = { dataDir: string; portfolio: string | null; group: string | null }
type Corr = Record<WealthType, ByType>
/** A deterministic period; its start is the previous period's end + 1. */
type Period = { end: number; returns: ByType }

const RUNS = [100, 500, 1000, 2000, 5000, 10000]
const DEFAULT_TAX = 15

const pctOf = (f: number, digits = 1) => `${(f * 100).toFixed(digits)}%`
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, Number.isFinite(v) ? v : lo))

/** `count` contiguous periods over 1..horizon, as even as they divide. */
function splitEvenly(count: number, horizon: number, returns: ByType[]): Period[] {
  const k = Math.max(1, Math.min(count, horizon))
  return Array.from({ length: k }, (_, i) => ({
    end: i === k - 1 ? horizon : Math.round(((i + 1) * horizon) / k),
    returns: { ...(returns[i] ?? returns[returns.length - 1]) },
  }))
}

function errorOf(e: unknown): ApiError {
  return e instanceof ApiError ? e : new ApiError(0, String(e))
}

export function Retirement({ dataDir, portfolio, group }: Scope) {
  const [presets, setPresets] = useState<WealthPreset[] | null>(null)
  const [presetError, setPresetError] = useState<ApiError | null>(null)

  // Plan
  const [n, setN] = useState(15)
  const [m, setM] = useState(30)
  const [monthly, setMonthly] = useState(0)
  const [spending, setSpending] = useState<number | null>(null)
  /** The scope's value couldn't be read, so there is no suggested amount. */
  const [noDefault, setNoDefault] = useState(false)
  const [basis, setBasis] = useState<'after_tax' | 'before_tax'>('after_tax')
  const [tax, setTax] = useState(DEFAULT_TAX)
  const [inflation, setInflation] = useState(3)
  const [rebalance, setRebalance] = useState(true)
  const [method, setMethod] = useState<'monte_carlo' | 'deterministic'>('monte_carlo')
  const [todayDollars, setTodayDollars] = useState(false)

  // Assumptions
  const [presetName, setPresetName] = useState('')
  const [runs, setRuns] = useState(2000)
  const [returns, setReturns] = useState<ByType | null>(null)
  const [vols, setVols] = useState<ByType | null>(null)
  const [corr, setCorr] = useState<Corr | null>(null)
  const [periods, setPeriods] = useState<Period[]>([])

  // Result
  const [result, setResult] = useState<WealthProjection | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState(false)
  const seq = useRef(0)

  const horizon = n + m

  const applyPreset = (p: WealthPreset) => {
    setPresetName(p.name)
    setReturns({ ...p.returns_pct })
    setVols({ ...p.vols_pct })
    setCorr(Object.fromEntries(WEALTH_TYPES.map((t) => [t, { ...p.correlations[t] }])) as Corr)
  }

  useEffect(() => {
    let live = true
    fetchWealthPresets()
      .then((ps) => {
        if (!live) return
        setPresets(ps)
        applyPreset(ps[0])
        setPeriods(splitEvenly(1, 45, [ps[0].returns_pct]))
      })
      .catch((e) => live && setPresetError(errorOf(e)))
    return () => { live = false }
  }, [])

  // Default spending: the before-tax withdrawal is 4% of the scope's value
  // today, stated after tax at the default rate, rounded to $1,000.
  useEffect(() => {
    let live = true
    setSpending(null)
    setNoDefault(false)
    setResult(null) // a result for the previous scope must not show under this one
    fetchDashboard(dataDir, portfolio, group)
      .then((d) => live && setSpending(Math.max(0, Math.round((d.market_value * 0.04 * (1 - DEFAULT_TAX / 100)) / 1000) * 1000)))
      // Never fall back to $0: that would show a 100% survival nobody chose.
      .catch(() => live && setNoDefault(true))
    return () => { live = false }
  }, [dataDir, portfolio, group])

  // Periods stay contiguous over 1..N+M. When the horizon moves, keep the
  // boundaries the user set (so a bad stretch stays at retirement) and only
  // stretch or shrink the last period; re-split evenly only if they no longer fit.
  useEffect(() => {
    setPeriods((ps) => {
      if (!ps.length || ps[ps.length - 1].end === horizon) return ps
      const kept = ps.slice(0, -1)
      if (kept.length && kept[kept.length - 1].end >= horizon) {
        return splitEvenly(ps.length, horizon, ps.map((p) => p.returns))
      }
      return [...kept, { ...ps[ps.length - 1], end: horizon }]
    })
  }, [horizon])

  const ready = spending !== null && returns && vols && corr && periods.length > 0
    && periods[periods.length - 1].end === horizon

  useEffect(() => {
    if (!ready) return
    const body: WealthProjectionRequest = {
      method, years_to_retirement: n, retirement_years: m, monthly_contribution: monthly,
      spending: spending!, spending_basis: basis, tax_rate_pct: tax, inflation_pct: inflation,
      rebalance, num_simulations: runs,
      ...(method === 'monte_carlo'
        ? { returns_pct: returns!, vols_pct: vols!, correlations: corr! }
        : {
            periods: periods.map((p, i) => ({
              start_year: i === 0 ? 1 : periods[i - 1].end + 1, end_year: p.end, returns_pct: p.returns,
            })),
          }),
    }
    const mine = ++seq.current
    setBusy(true)
    const t = setTimeout(() => {
      fetchWealthProjection(body, { dataDir, portfolio, group })
        .then((r) => { if (mine === seq.current) { setResult(r); setError(null) } })
        // Drop the previous result: it answers settings the user has since changed.
        .catch((e) => { if (mine === seq.current) { setResult(null); setError(errorOf(e)) } })
        .finally(() => { if (mine === seq.current) setBusy(false) })
    }, 400)
    return () => clearTimeout(t)
  }, [ready, dataDir, portfolio, group, method, n, m, monthly, spending, basis, tax, inflation,
      rebalance, runs, returns, vols, corr, periods])

  if (presetError) {
    return (
      <div className="card state">
        <h2>Can’t load the retirement projection</h2>
        <p>{presetError.status === 0 ? 'The API isn’t responding.' : presetError.message}</p>
        {presetError.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }

  const r = result
  /** Display only: nominal dollars at year index i, or today's dollars. */
  const shown = (v: number, i: number) => (todayDollars ? v / (1 + inflation / 100) ** i : v)
  const bands = r && {
    p10: r.bands.p10.map(shown), p25: r.bands.p25.map(shown), p50: r.bands.p50.map(shown),
    p75: r.bands.p75.map(shown), p90: r.bands.p90.map(shown),
  }
  const single = r ? r.comparison.length === 0 : method === 'deterministic'
  const dollarsNote = todayDollars ? 'in today’s dollars' : 'in future dollars'

  const numField = (id: string, label: string, value: number, set: (v: number) => void,
                    opts: { min?: number; max?: number; step?: number } = {}) => (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="number" min={opts.min} max={opts.max} step={opts.step ?? 1} value={value}
             onChange={(e) => set(clamp(+e.target.value, opts.min ?? 0, opts.max ?? Number.MAX_SAFE_INTEGER))} />
    </div>
  )

  const setCorrCell = (a: WealthType, b: WealthType, v: number) => {
    const x = clamp(v, -1, 1)
    setCorr((c) => c && ({ ...c, [a]: { ...c[a], [b]: x }, [b]: { ...c[b], [a]: x } }))
  }

  const setPeriodEnd = (i: number, end: number) => setPeriods((ps) => {
    const lo = (i === 0 ? 0 : ps[i - 1].end) + 1
    const hi = horizon - (ps.length - 1 - i)
    return ps.map((p, j) => (j === i ? { ...p, end: clamp(end, lo, hi) } : p))
  })
  const setPeriodReturn = (i: number, t: WealthType, v: number) =>
    setPeriods((ps) => ps.map((p, j) => (j === i ? { ...p, returns: { ...p.returns, [t]: v } } : p)))

  return (
    <div className="stack">
      <section className="card pad">
        <h2 className="h2">Plan</h2>
        <div className="controls">
          {numField('rt-n', 'Retire in (years)', n, setN, { min: 0, max: Math.min(50, 80 - m) })}
          {numField('rt-monthly', 'Add per month until then', monthly, setMonthly, { min: 0, step: 250 })}
          {numField('rt-m', 'Retirement lasts (years)', m, setM, { min: 1, max: Math.min(60, 80 - n) })}
        </div>
        <div className="controls" style={{ marginTop: 12 }}>
          <div className="field">
            <label htmlFor="rt-spend">Spend per year (today’s $)</label>
            <input id="rt-spend" type="number" min={0} step={1000} value={spending ?? ''}
                   disabled={spending === null && !noDefault}
                   onChange={(e) => setSpending(clamp(+e.target.value, 0, 1e12))} />
          </div>
          <div className="field">
            <label>Amount is</label>
            <div style={{ display: 'flex', gap: 6 }}>
              <button className="seg" aria-pressed={basis === 'after_tax'} onClick={() => setBasis('after_tax')}>After tax</button>
              <button className="seg" aria-pressed={basis === 'before_tax'} onClick={() => setBasis('before_tax')}>Before tax</button>
            </div>
          </div>
          {numField('rt-tax', 'Approx. flat tax rate %', tax, setTax, { min: 0, max: 60, step: 0.5 })}
          {numField('rt-infl', 'Inflation %', inflation, setInflation, { min: 0, max: 20, step: 0.1 })}
        </div>
        <div className="toolbar">
          <button className="seg" aria-pressed={method === 'monte_carlo'} onClick={() => setMethod('monte_carlo')}>Monte Carlo</button>
          <button className="seg" aria-pressed={method === 'deterministic'} onClick={() => setMethod('deterministic')}>Deterministic periods</button>
          <span className="spacer" />
          <label className="lg" style={{ fontSize: 12.5 }}>
            <input type="checkbox" checked={rebalance} onChange={(e) => setRebalance(e.target.checked)} />
            Rebalance yearly to today’s mix
          </label>
          <label className="lg" style={{ fontSize: 12.5 }}>
            <input type="checkbox" checked={todayDollars} onChange={(e) => setTodayDollars(e.target.checked)} />
            Show in today’s dollars
          </label>
        </div>
        {spending === null && noDefault && (
          <div className="note" style={{ paddingTop: 10 }}>
            Couldn’t read this scope’s value to suggest an amount. Enter a spending amount to run the projection.
          </div>
        )}
        {r && (
          <div className="note" style={{ paddingTop: 10 }}>
            {basis === 'after_tax'
              ? <>Withdraws <b>{usd(r.spending_before_tax)}</b>/yr before tax in today’s dollars, at a {tax}% tax rate.</>
              : <>Leaves <b>{usd(r.spending_after_tax)}</b>/yr after tax in today’s dollars, at a {tax}% tax rate.</>}
            {' '}Grows with inflation from today; contributions stay flat.
          </div>
        )}
      </section>

      {error && (
        <div className="card state">
          <h2>Can’t run the projection</h2>
          <p>{error.status === 0 ? 'The API isn’t responding.' : error.message}</p>
          {error.status === 0 && (
            <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
          )}
        </div>
      )}

      {!error && (<>
      <section className="card hero" style={{ opacity: busy && r ? 0.6 : 1, transition: 'opacity .15s' }}>
        {!r ? <div className="skeleton" style={{ height: 80 }} /> : (
          <div className="statrow">
            <div className="stat sm">
              <div className="k">Survival</div>
              <div className="v num" style={{ color: cssVar(r.survival >= 0.9 ? '--pos' : r.survival >= 0.75 ? '--ink' : '--neg') }}>
                {pctOf(r.survival, 0)}
              </div>
              <div className="note">{single ? 'money lasts the full retirement' : 'of runs have money left at the end'}</div>
            </div>
            <div className="stat sm">
              <div className="k">At retirement {single ? '' : '(median)'}</div>
              <div className="v num">{usd(shown(r.value_at_retirement, r.retirement_index))}</div>
              <div className="note">{r.calendar_years[r.retirement_index]}, {dollarsNote}</div>
            </div>
            <div className="stat sm">
              <div className="k">First-year withdrawal rate</div>
              <div className="v num">{r.first_year_rate == null ? '—' : pctOf(r.first_year_rate)}</div>
              <div className="note">
                {usd(r.first_year_withdrawal)} before tax in {r.calendar_years[r.retirement_index] + 1}
                {basis === 'after_tax' && r.first_year_rate != null && <> · {pctOf(r.first_year_rate * (1 - tax / 100))} after tax</>}
              </div>
            </div>
            <div className="stat sm">
              <div className="k">Runs out {single ? '' : '(median, when it does)'}</div>
              <div className="v num">{r.runs_out_calendar_year ?? 'Never'}</div>
              <div className="note">
                {r.runs_out_year_index == null
                  ? 'money lasts in every run'
                  : `${Math.round(r.runs_out_year_index)} yrs into retirement${single ? '' : ` · in ${pctOf(1 - r.survival, 0)} of runs`}`}
              </div>
            </div>
          </div>
        )}
      </section>

      <section className="card pad">
        <h2 className="h2">Portfolio value, {dollarsNote}</h2>
        {!r || !bands ? <div className="skeleton" style={{ height: 300 }} /> : (
          <>
            <BandChart x={r.calendar_years} bands={bands} single={single}
                       marker={{ index: r.retirement_index, label: 'Retirement' }} />
            {!single && (
              <div className="legend row">
                <div className="lg" style={{ flex: 'none' }}><i className="dot" style={{ background: cssVar('--c4'), opacity: 0.24 }} /><span className="nm">Middle 50%</span></div>
                <div className="lg" style={{ flex: 'none' }}><i className="dot" style={{ background: cssVar('--c4'), opacity: 0.14 }} /><span className="nm">10th–90th percentile</span></div>
                <div className="lg" style={{ flex: 'none' }}><i className="dot" style={{ background: cssVar('--c4') }} /><span className="nm">Median</span></div>
              </div>
            )}
            <div className="note" style={{ paddingTop: 10 }}>
              Yearly steps from today’s holdings ({usd(Object.values(r.start_by_type).reduce((a, b) => a + b, 0))}),
              by asset type. {single
                ? 'One path of fixed returns per period.'
                : 'Returns are drawn as correlated normal yearly returns, so real-world fat tails are understated.'}
              {' '}Taxes are a flat approximation on withdrawals only; no other income is counted.
            </div>
            {r.left_out.length > 0 && (
              <div className="note">
                Left out: {r.left_out.map((x) => `${x.ticker} (${x.account}: ${x.reason})`).join(', ')}.
              </div>
            )}
            {r.correlations_adjusted && (
              <div className="note">Correlations were adjusted to a valid matrix.</div>
            )}
          </>
        )}
      </section>

      </>)}

      {r && r.comparison.length > 0 && (
        <section className="card pad">
          <h2 className="h2">Spending levels, same return paths</h2>
          <div className="tablescroll">
            <table>
              <thead>
                <tr>
                  <th>Spending ({basis === 'after_tax' ? 'after tax' : 'before tax'})</th>
                  <th className="r">Before tax</th><th className="r">Survival</th>
                  <th className="r">Median end</th><th className="r">10th pct end</th><th className="r">Runs out (median)</th>
                </tr>
              </thead>
              <tbody>
                {r.comparison.map((c) => (
                  <tr key={c.fraction} style={c.fraction === 1 ? { fontWeight: 600 } : undefined}>
                    <td className="num">{usd(c.spending)} <span className="note">({Math.round(c.fraction * 100)}%)</span></td>
                    <td className="r num">{usd(c.spending_before_tax)}</td>
                    <td className="r num">{pctOf(c.survival, 0)}</td>
                    <td className="r num">{usd(shown(c.median_end, horizon))}</td>
                    <td className="r num">{usd(shown(c.p10_end, horizon))}</td>
                    <td className="r num">{c.median_runs_out_year_index == null ? '—' : `${Math.round(c.median_runs_out_year_index)} yrs in`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {r && (
        <section className="card pad">
          <h2 className="h2">Milestones, {dollarsNote}</h2>
          <div className="tablescroll">
            <table>
              <thead>
                <tr>
                  <th>Year</th>
                  {single ? <th className="r">Value</th> : (
                    <><th className="r">10th</th><th className="r">25th</th><th className="r">Median</th><th className="r">75th</th><th className="r">90th</th></>
                  )}
                </tr>
              </thead>
              <tbody>
                {r.milestones.map((ms) => (
                  <tr key={ms.year_index} style={ms.year_index === r.retirement_index ? { fontWeight: 600 } : undefined}>
                    <td>{ms.calendar_year} <span className="note">(year {ms.year_index}{ms.year_index === r.retirement_index ? ', retirement' : ''})</span></td>
                    {single ? <td className="r num">{usd(shown(ms.p50, ms.year_index))}</td> : (
                      (['p10', 'p25', 'p50', 'p75', 'p90'] as const).map((k) => (
                        <td key={k} className="r num">{usd(shown(ms[k], ms.year_index))}</td>
                      ))
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="card pad">
        <h2 className="h2">Assumptions</h2>
        {!presets || !returns || !vols || !corr ? <div className="skeleton" style={{ height: 160 }} /> : method === 'monte_carlo' ? (
          <>
            <div className="controls">
              <div className="field">
                <label htmlFor="rt-preset">Preset</label>
                <select id="rt-preset" value={presetName}
                        onChange={(e) => { const p = presets.find((x) => x.name === e.target.value); if (p) applyPreset(p) }}>
                  {presets.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
                </select>
              </div>
              <div className="field">
                <label htmlFor="rt-runs">Runs</label>
                <select id="rt-runs" value={runs} onChange={(e) => setRuns(+e.target.value)}>
                  {RUNS.map((x) => <option key={x} value={x}>{x.toLocaleString('en-US')}</option>)}
                </select>
              </div>
            </div>
            <div className="note" style={{ paddingTop: 6 }}>
              {presets.find((p) => p.name === presetName)?.description}
            </div>
            <div className="tablescroll" style={{ marginTop: 10 }}>
              <table>
                <thead><tr><th>Per year</th>{WEALTH_TYPES.map((t) => <th key={t} className="r">{t}</th>)}</tr></thead>
                <tbody>
                  <tr>
                    <td>Return %</td>
                    {WEALTH_TYPES.map((t) => (
                      <td key={t} className="r">
                        <input aria-label={`${t} return %`} type="number" step={0.1} style={{ width: 70 }} value={returns[t]}
                               onChange={(e) => setReturns({ ...returns, [t]: clamp(+e.target.value, -50, 50) })} />
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <td>Volatility %</td>
                    {WEALTH_TYPES.map((t) => (
                      <td key={t} className="r">
                        <input aria-label={`${t} volatility %`} type="number" step={0.5} min={0} style={{ width: 70 }} value={vols[t]}
                               onChange={(e) => setVols({ ...vols, [t]: clamp(+e.target.value, 0, 100) })} />
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
            <h2 className="h2" style={{ marginTop: 18 }}>Correlations</h2>
            <div className="tablescroll">
              <table>
                <thead><tr><th />{WEALTH_TYPES.map((t) => <th key={t} className="r">{t}</th>)}</tr></thead>
                <tbody>
                  {WEALTH_TYPES.map((a) => (
                    <tr key={a}>
                      <td>{a}</td>
                      {WEALTH_TYPES.map((b) => (
                        <td key={b} className="r">
                          {a === b ? <span className="num">1.00</span> : (
                            <input aria-label={`Correlation ${a} ${b}`} type="number" step={0.05} min={-1} max={1}
                                   style={{ width: 70 }} value={corr[a][b]}
                                   onChange={(e) => setCorrCell(a, b, +e.target.value)} />
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="note" style={{ paddingTop: 6 }}>Editing a cell sets its mirror too.</div>
          </>
        ) : (
          <>
            <div className="note">
              Fixed returns per period, counted in years from today. Retirement starts in year {n + 1}
              {r ? ` (${r.calendar_years[0] + n + 1})` : ''}: put a bad stretch there to test the sequence of returns.
            </div>
            <div className="tablescroll" style={{ marginTop: 10 }}>
              <table>
                <thead><tr><th>Years</th>{WEALTH_TYPES.map((t) => <th key={t} className="r">{t} %</th>)}<th /></tr></thead>
                <tbody>
                  {periods.map((p, i) => {
                    const start = i === 0 ? 1 : periods[i - 1].end + 1
                    const last = i === periods.length - 1
                    return (
                      <tr key={i}>
                        <td style={{ whiteSpace: 'nowrap' }}>
                          {start}–{last ? <span className="num">{p.end}</span> : (
                            <input aria-label={`Period ${i + 1} end year`} type="number" style={{ width: 60 }}
                                   min={start} max={horizon - (periods.length - 1 - i)} value={p.end}
                                   onChange={(e) => setPeriodEnd(i, +e.target.value)} />
                          )}
                        </td>
                        {WEALTH_TYPES.map((t) => (
                          <td key={t} className="r">
                            <input aria-label={`Period ${i + 1} ${t} return %`} type="number" step={0.5} style={{ width: 64 }}
                                   value={p.returns[t]} onChange={(e) => setPeriodReturn(i, t, clamp(+e.target.value, -99, 100))} />
                          </td>
                        ))}
                        <td>
                          {periods.length > 1 && (
                            <button className="seg" onClick={() => setPeriods((ps) => splitEvenly(ps.length - 1, horizon, ps.filter((_, j) => j !== i).map((x) => x.returns)))}>
                              Remove
                            </button>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {periods.length < 3 && horizon > periods.length && (
              <div className="toolbar">
                <button className="seg" onClick={() => setPeriods((ps) => splitEvenly(ps.length + 1, horizon, [...ps.map((x) => x.returns), ps[ps.length - 1].returns]))}>
                  Add a period
                </button>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  )
}
