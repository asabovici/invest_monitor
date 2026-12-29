import { useEffect, useMemo, useState } from 'react'
import {
  ApiError, fetchDashboard, fetchPriceReturns, type PriceReturns,
} from '../api'
import { colorForKey } from '../lib'
import { LineChart, type LineSeries } from '../components/LineChart'

const PERIODS: { label: string; months: number | null }[] = [
  { label: '1M', months: 1 }, { label: '3M', months: 3 }, { label: '6M', months: 6 },
  { label: '1Y', months: 12 }, { label: 'All', months: null },
]
const INITIAL_PICKS = 5
const MAX_PICKS = 20 // the API's limit per request

const startFor = (months: number | null): string | null => {
  if (months === null) return null
  const d = new Date()
  d.setMonth(d.getMonth() - months)
  return d.toISOString().slice(0, 10)
}

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

/** Each price divided by its first price in the window, times 100. A display
 *  rescale of prices the server sent, so tickers at $30 and $500 share an axis. */
const scaleTo100 = (values: (number | null)[]) => {
  const first = values.find((v): v is number => v !== null)
  return first ? values.map((v) => (v === null ? null : (v / first) * 100)) : values
}

function ErrorCard({ error, what }: { error: ApiError; what: string }) {
  return (
    <div className="card state">
      <h2>Can’t load {what}</h2>
      <p>{error.status === 0 ? 'The API isn’t responding.' : error.message}</p>
      {error.status === 0 && (
        <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
      )}
    </div>
  )
}

export function Prices(
  { dataDir, portfolio, group }: { dataDir: string; portfolio: string | null; group: string | null },
) {
  // Ticker options: the scope's holdings, one per ticker, largest first.
  const [options, setOptions] = useState<string[] | null>(null)
  const [optionsError, setOptionsError] = useState<ApiError | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [months, setMonths] = useState<number | null>(12)
  const [scaled, setScaled] = useState(true)
  const [rep, setRep] = useState<PriceReturns | null>(null)
  const [error, setError] = useState<ApiError | null>(null)

  useEffect(() => {
    let live = true
    setOptions(null); setOptionsError(null); setPicked([]); setRep(null)
    fetchDashboard(dataDir, portfolio, group)
      .then((snap) => {
        if (!live) return
        const value = new Map<string, number>()
        for (const h of snap.holdings) value.set(h.ticker, (value.get(h.ticker) ?? 0) + h.market_value)
        const sorted = [...value.entries()].sort((a, b) => b[1] - a[1]).map(([t]) => t)
        setOptions(sorted)
        setPicked(sorted.slice(0, INITIAL_PICKS))
      })
      .catch((e) => live && setOptionsError(asError(e)))
    return () => { live = false }
  }, [dataDir, portfolio, group])

  useEffect(() => {
    if (picked.length === 0) { setRep(null); return }
    let live = true
    setRep(null); setError(null)
    fetchPriceReturns(picked, startFor(months), dataDir)
      .then((d) => live && setRep(d))
      .catch((e) => live && setError(asError(e)))
    return () => { live = false }
  }, [dataDir, picked, months])

  const toggle = (t: string) =>
    setPicked((p) => (p.includes(t) ? p.filter((x) => x !== t)
      : p.length >= MAX_PICKS ? p : [...p, t]))

  const charted = useMemo(
    () => (rep ? rep.tickers.filter((t) => !rep.missing.includes(t)) : []),
    [rep],
  )

  if (optionsError) return <ErrorCard error={optionsError} what="holdings" />
  if (options === null) {
    return (
      <div className="stack" aria-busy="true" aria-label="Loading holdings">
        <div className="card skeleton" style={{ height: 140 }} />
        <div className="card skeleton" style={{ height: 380 }} />
      </div>
    )
  }
  if (options.length === 0) {
    return (
      <div className="card state">
        <h2>No holdings</h2>
        <p>There are no priced holdings in this scope to chart.</p>
      </div>
    )
  }

  const lines = (pick: (r: PriceReturns, t: string) => (number | null)[]): LineSeries[] =>
    rep ? charted.map((t) => ({ label: t, values: pick(rep, t), color: colorForKey(t) })) : []

  return (
    <div className="stack">
      <section className="card pad">
        <h2 className="h2">Tickers</h2>
        <div className="toolbar" style={{ flexWrap: 'wrap' }}>
          {options.map((t) => (
            <button key={t} className="seg" aria-pressed={picked.includes(t)}
                    onClick={() => toggle(t)}>{t}</button>
          ))}
        </div>
        <div className="toolbar">
          <label className="sub" style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
            <input type="checkbox" checked={scaled} onChange={(e) => setScaled(e.target.checked)} />
            Scale to 100
          </label>
          <div className="spacer" />
          <span className="sub">Period</span>
          {PERIODS.map((p) => (
            <button key={p.label} className="seg" aria-pressed={months === p.months}
                    onClick={() => setMonths(p.months)}>{p.label}</button>
          ))}
        </div>
        {picked.length >= MAX_PICKS && (
          <div className="note">At most {MAX_PICKS} tickers at a time. Unpick one to add another.</div>
        )}
      </section>

      {picked.length === 0 ? (
        <div className="card state">
          <h2>Pick a ticker</h2>
          <p>Choose one or more tickers above to chart them.</p>
        </div>
      ) : error ? (
        <ErrorCard error={error} what="prices" />
      ) : !rep ? (
        <div className="stack" aria-busy="true" aria-label="Loading prices">
          <div className="card skeleton" style={{ height: 380 }} />
        </div>
      ) : charted.length === 0 ? (
        <div className="card state">
          <h2>No stored prices</h2>
          <p>None of {rep.missing.join(', ')} has stored prices in this period.</p>
          <p className="sub">Cash and par holdings have none. For others, run Collect prices.</p>
        </div>
      ) : (
        <>
          <section className="card pad">
            <h2 className="h2">{scaled ? 'Price, scaled to 100' : 'Price'}</h2>
            <LineChart dates={rep.dates} format={scaled ? 'index' : 'usd'}
                       series={lines((r, t) => (scaled ? scaleTo100(r.prices[t]) : r.prices[t]))} />
          </section>
          <section className="card pad">
            <h2 className="h2">Cumulative return</h2>
            <LineChart dates={rep.dates} series={lines((r, t) => r.cumulative_returns[t])} />
          </section>
          <section className="card pad">
            <h2 className="h2">Daily returns</h2>
            <LineChart dates={rep.dates} series={lines((r, t) => r.daily_returns[t])} />
          </section>
          {rep.missing.length > 0 && (
            <div className="note">
              No stored prices in this period, not charted: {rep.missing.join(', ')}.
            </div>
          )}
        </>
      )}
    </div>
  )
}
