import { useState } from 'react'
import type { WealthBands } from '../api'
import { compact, cssVar, usd, useThemeTick, useWidth } from '../lib'

const H = 300, PAD_L = 8, PAD_R = 68, PAD_T = 22, PAD_B = 28

/**
 * Percentile bands over calendar years, with a dashed marker (retirement).
 * `single` draws only the median line: the deterministic method has one path.
 */
export function BandChart({ x, bands, marker, single = false }: {
  x: number[]
  bands: WealthBands
  marker?: { index: number; label: string }
  single?: boolean
}) {
  const [box, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  useThemeTick()

  const W = Math.max(320, width || 900)
  const n = x.length
  const hi = Math.max(1, ...(single ? bands.p50 : bands.p90)) * 1.05

  const X = (i: number) => PAD_L + (i / Math.max(1, n - 1)) * (W - PAD_L - PAD_R)
  const Y = (v: number) => PAD_T + (1 - v / hi) * (H - PAD_T - PAD_B)
  const line = (arr: number[]) => arr.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join('')
  const ribbon = (upper: number[], lower: number[]) => {
    const out = upper.map((v, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(v).toFixed(1)}`)
    for (let i = lower.length - 1; i >= 0; i--) out.push(`L${X(i).toFixed(1)},${Y(lower[i]).toFixed(1)}`)
    return `${out.join('')}Z`
  }

  const accent = cssVar('--c4')
  const grid = cssVar('--grid'), ink3 = cssVar('--ink-3'), ink2 = cssVar('--ink-2'), card = cssVar('--card')
  const ticks = Array.from({ length: 5 }, (_, i) => (hi * i) / 4)
  const step = Math.max(1, Math.ceil(n / 7))

  const rows: [string, number[]][] = single
    ? [['Value', bands.p50]]
    : [['Best 10%', bands.p90], ['Upper 25%', bands.p75], ['Median', bands.p50],
       ['Lower 25%', bands.p25], ['Worst 10%', bands.p10]]

  return (
    <div className="plotwrap" ref={box}>
      <svg className="plot" viewBox={`0 0 ${W} ${H}`} height={H} role="img"
           aria-label={single ? 'Projected portfolio value' : 'Projected portfolio value, 10th to 90th percentile'}>
        {ticks.map((v, i) => (
          <g key={i}>
            <line x1={PAD_L} x2={W - PAD_R} y1={Y(v)} y2={Y(v)} stroke={grid} strokeDasharray="3 4" />
            <text x={W - PAD_R + 8} y={Y(v) + 4} fill={ink3} fontSize="11">{compact(v)}</text>
          </g>
        ))}

        {!single && <path d={ribbon(bands.p90, bands.p10)} fill={accent} opacity="0.14" />}
        {!single && <path d={ribbon(bands.p75, bands.p25)} fill={accent} opacity="0.24" />}
        <path d={line(bands.p50)} fill="none" stroke={accent} strokeWidth="2" strokeLinecap="round" />

        {marker && marker.index > 0 && marker.index < n && (
          <g>
            <line x1={X(marker.index)} x2={X(marker.index)} y1={PAD_T - 6} y2={H - PAD_B}
                  stroke={ink2} strokeDasharray="5 4" />
            <text x={X(marker.index) + 5} y={PAD_T - 8} fill={ink2} fontSize="11" fontWeight="600">
              {marker.label}
            </text>
          </g>
        )}

        {x.map((year, i) => i % step === 0 ? (
          <text key={i} x={X(i)} y={H - 6} fill={ink3} fontSize="11"
                textAnchor={i === 0 ? 'start' : i + step >= n ? 'end' : 'middle'}>
            {year}
          </text>
        ) : null)}

        {hover !== null && (
          <g pointerEvents="none">
            <line x1={X(hover)} x2={X(hover)} y1={PAD_T} y2={H - PAD_B} stroke={ink3} />
            <circle cx={X(hover)} cy={Y(bands.p50[hover])} r="5" fill={accent} stroke={card} strokeWidth="2" />
          </g>
        )}

        <rect x={PAD_L} y={0} width={W - PAD_L - PAD_R} height={H} fill="transparent"
              style={{ cursor: 'crosshair' }}
              onPointerMove={(e) => {
                const r = e.currentTarget.getBoundingClientRect()
                const i = Math.round(((e.clientX - r.left) / r.width) * (n - 1))
                setHover(Math.max(0, Math.min(n - 1, i)))
              }}
              onPointerLeave={() => setHover(null)} />
      </svg>

      {hover !== null && (
        <div className="tip" style={{
          left: `${(X(hover) / W) * 100}%`,
          top: `${(Y((single ? bands.p50 : bands.p90)[hover]) / H) * 100}%`,
        }}>
          <div className="d">{x[hover]}</div>
          {rows.map(([label, arr]) => (
            <div className="r" key={label}>
              <span className="lbl">{label}</span>
              <b className="num">{usd(arr[hover])}</b>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
