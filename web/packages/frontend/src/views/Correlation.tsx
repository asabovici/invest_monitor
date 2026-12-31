import { useEffect, useMemo, useState } from 'react'
import { ApiError, fetchCorrelation, type CorrelationReport } from '../api'
import { cssVar } from '../lib'
import { Heatmap } from '../components/Heatmap'
import { NeedsPortfolio } from '../components/NeedsPortfolio'

interface Pair { a: string; b: string; v: number }

/** Upper triangle only (a pair appears once), strongest first by |r|. */
function topPairs(r: CorrelationReport, n: number, flat: Set<string>): Pair[] {
  const out: Pair[] = []
  r.tickers.forEach((a, i) => {
    if (flat.has(a)) return
    for (const b of r.tickers.slice(i + 1)) {
      if (flat.has(b)) continue
      const v = r.matrix[a]?.[b]
      if (Number.isFinite(v)) out.push({ a, b, v })
    }
  })
  return out.sort((x, y) => Math.abs(y.v) - Math.abs(x.v)).slice(0, n)
}

export function Correlation(
  { dataDir, portfolio }: { dataDir: string; portfolio: string | null },
) {
  const [data, setData] = useState<CorrelationReport | null>(null)
  const [error, setError] = useState<ApiError | null>(null)

  useEffect(() => {
    if (!portfolio) return
    let live = true
    setData(null); setError(null)
    fetchCorrelation(portfolio, dataDir)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(e instanceof ApiError ? e : new ApiError(0, String(e))))
    return () => { live = false }
  }, [dataDir, portfolio])

  // The API fills an undefined correlation with 0. A constant-price holding
  // (cash, a held-to-maturity bond) has none with anything — its whole row
  // is 0, diagonal included — and showing that as "uncorrelated" would be
  // wrong, so those tickers are marked n/a instead.
  const flat = useMemo(() => new Set(
    (data?.tickers ?? []).filter((t) =>
      data!.tickers.every((u) => data!.matrix[t]?.[u] === 0))), [data])
  const pairs = useMemo(() => (data ? topPairs(data, 15, flat) : []), [data, flat])
  // For every other ticker the diagonal must be 1.0; if not, the matrix is
  // being indexed transposed.
  const badDiag = data?.tickers.some(
    (t) => !flat.has(t) && Math.abs((data.matrix[t]?.[t] ?? 1) - 1) > 0.01)

  if (!portfolio) return <NeedsPortfolio what="Correlation" />

  if (error) {
    return (
      <div className="card state">
        <h2>Can’t load correlations</h2>
        <p>{error.status === 0 ? 'The API isn’t responding.' : error.message}</p>
        {error.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }

  if (!data) {
    return <div className="card skeleton" style={{ height: 420 }}
                aria-busy="true" aria-label="Loading correlations" />
  }

  if (data.tickers.length < 2) {
    return (
      <div className="card state">
        <h2>Not enough holdings</h2>
        <p>Correlation needs at least two holdings with price history.</p>
      </div>
    )
  }

  return (
    <div className="stack">
      <section className="card pad hide-narrow">
        <h2 className="h2">Correlation matrix — {data.tickers.length} holdings</h2>
        <div className="tablescroll">
          <Heatmap tickers={data.tickers} matrix={data.matrix} flat={flat} />
        </div>
        <div className="note" style={{ paddingTop: 12 }}>
          Correlation is computed over whatever price history both tickers share, so a
          recently added holding is measured on a shorter window than the rest.
          {flat.size > 0 && ` ${[...flat].join(', ')} ${flat.size === 1 ? 'has' : 'have'} no price variation, so ${flat.size === 1 ? 'its' : 'their'} correlation is undefined and shown as n/a.`}
          {badDiag && ' Warning: the diagonal is not 1.00 — the matrix may be mis-indexed.'}
        </div>
      </section>

      <section className="card pad">
        <h2 className="h2">Most correlated pairs</h2>
        <p className="note show-narrow">
          The full grid needs a wider screen; the strongest pairs are listed here instead.
        </p>
        <div className="tablescroll">
          <table>
            <thead>
              <tr><th>Pair</th><th className="r">Correlation</th></tr>
            </thead>
            <tbody>
              {pairs.map((p) => (
                <tr key={`${p.a}|${p.b}`}>
                  <td>{p.a} / {p.b}</td>
                  <td className="r num"
                      style={{ color: cssVar(p.v < 0 ? '--neg' : '--c2') }}>
                    {p.v.toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="note" style={{ paddingTop: 12 }}>
          Strongest by absolute value; negative pairs are the diversifiers.
        </div>
      </section>
    </div>
  )
}
