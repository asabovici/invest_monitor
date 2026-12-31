/** Signed correlation grid. Diverging scale: --neg at -1, the card colour at
 *  0, --c2 at +1, mixed in oklch so the midpoint stays clean rather than
 *  muddy. The poles pass the dataviz validator in both themes (CVD dE 20.2,
 *  normal-vision dE 27+). Colours are CSS var() references, so they follow
 *  the theme without a re-render. Cells are plain divs: a 33x33 matrix is
 *  1,089 of them, which is cheap as DOM and not as individually-wired SVG. */
const CELL = 22

const fill = (v: number) => {
  const a = Math.min(1, Math.abs(v)) * 100
  const pole = v < 0 ? '--neg' : '--c2'
  return `color-mix(in oklch, var(${pole}) ${a.toFixed(1)}%, var(--card))`
}

export function Heatmap(
  { tickers, matrix, flat = new Set<string>() }: {
    tickers: string[]; matrix: Record<string, Record<string, number>>
    /** Tickers with no price variation: their correlation is undefined, so
     *  their cells read n/a rather than a misleading 0. */
    flat?: Set<string>
  },
) {
  const short = (t: string) => (t.length > 4 ? t.slice(0, 4) : t)
  return (
    <div>
      <div className="heat" role="img"
           aria-label={`Correlation matrix of ${tickers.length} holdings`}
           style={{ gridTemplateColumns: `auto repeat(${tickers.length}, ${CELL}px)` }}>
        <div />
        {tickers.map((t) => (
          <div key={`c-${t}`} className="hl col" title={t} style={{ width: CELL }}>{short(t)}</div>
        ))}
        {tickers.map((r) => (
          <Row key={r} row={r} tickers={tickers} matrix={matrix} short={short} flat={flat} />
        ))}
      </div>
      <div className="heatlegend">
        <span className="num">−1</span><span className="bar" /><span className="num">+1</span>
        <span>negative · none · positive</span>
      </div>
    </div>
  )
}

function Row(
  { row, tickers, matrix, short, flat }: {
    row: string; tickers: string[]; flat: Set<string>
    matrix: Record<string, Record<string, number>>
    short: (t: string) => string
  },
) {
  return (
    <>
      <div className="hl row" title={row} style={{ height: CELL }}>{short(row)}</div>
      {tickers.map((c) => {
        const v = matrix[row]?.[c]
        const ok = Number.isFinite(v) && !flat.has(row) && !flat.has(c)
        return (
          <div key={c} className={`hc${row === c ? ' diag' : ''}`}
               title={`${row} / ${c}: ${ok ? v.toFixed(2) : 'n/a (no price variation)'}`}
               style={{ background: ok ? fill(v) : 'transparent' }} />
        )
      })}
    </>
  )
}
