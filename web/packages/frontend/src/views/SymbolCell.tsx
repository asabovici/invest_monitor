import { useRef, useState } from 'react'
import { ApiError, setUnderlyingSymbol, type HoldingRow } from '../api'

const SOURCE_TAG: Record<string, string> = {
  holding: 'holding', openfigi: 'OpenFIGI', manual: 'manual', direct: 'direct',
}

/** The Symbol cell of a holdings row: symbol, source tag, priced mark and the manual override. */
export function SymbolCell(
  { row, dataDir, onSaved }: { row: HoldingRow; dataDir: string; onSaved: () => void },
) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const [error, setError] = useState<string | null>(null)
  const key = row.underlying_key
  const tag = row.symbol_source ? SOURCE_TAG[row.symbol_source] : undefined

  const save = (symbol: string | null) => {
    if (key === null || inFlight.current) return
    inFlight.current = true
    setError(null); setBusy(true)
    setUnderlyingSymbol(key, symbol, dataDir)
      .then(() => { setEditing(false); onSaved() })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)))
      .finally(() => { inFlight.current = false; setBusy(false) })
  }

  return (
    <td style={{ whiteSpace: 'nowrap' }}>
      <span style={{ fontWeight: 600 }}>{row.symbol ?? '—'}</span>
      {tag && <span className="sub"> {tag}</span>}
      {row.priced && <span title="Has prices" aria-label="priced"> ✓</span>}
      {key !== null && !editing && (
        <>
          {' '}
          <button type="button" className="seg" aria-pressed="false"
                  onClick={() => { setText(row.symbol_source === 'manual' ? row.symbol ?? '' : ''); setError(null); setEditing(true) }}>
            Set symbol
          </button>
          {row.symbol_source === 'manual' && (
            <>
              {' '}
              <button type="button" className="seg" aria-pressed="false" disabled={busy}
                      onClick={() => save(null)}>
                {busy ? 'Clearing…' : 'Clear'}
              </button>
            </>
          )}
        </>
      )}
      {key !== null && editing && (
        <>
          {' '}
          <input type="text" value={text} autoComplete="off" placeholder="Symbol" disabled={busy}
                 aria-label="Symbol" style={{ width: 90 }}
                 onChange={(e) => setText(e.target.value)} />{' '}
          <button type="button" className="seg" aria-pressed="true" disabled={busy || !text.trim()}
                  onClick={() => save(text.trim())}>
            {busy ? 'Saving…' : 'Save'}
          </button>{' '}
          <button type="button" className="seg" aria-pressed="false" disabled={busy}
                  onClick={() => setEditing(false)}>Cancel</button>
        </>
      )}
      {error && <div role="alert" style={{ color: 'var(--neg)', whiteSpace: 'normal' }}>{error}</div>}
    </td>
  )
}
