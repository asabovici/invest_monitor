import { useEffect, useRef, useState } from 'react'
import { ApiError, setUnderlyingSymbol, type HoldingRow } from '../api'

const SOURCE_TAG: Record<string, string> = {
  holding: 'holding', openfigi: 'OpenFIGI', manual: 'manual', direct: 'direct',
  pending: 'pending', none: 'no symbol',
}

/** The Symbol cell of a holdings row: symbol, source tag, priced mark and the manual override. */
export function SymbolCell(
  { row, dataDir, onSaved }: { row: HoldingRow; dataDir: string; onSaved: () => void },
) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const mounted = useRef(true)
  const editKey = useRef<string | null>(null) // the underlying the open editor belongs to
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const [error, setError] = useState<string | null>(null)
  const key = row.underlying_key
  const tag = row.symbol_source ? SOURCE_TAG[row.symbol_source] : undefined

  const save = (symbol: string | null) => {
    const target = editKey.current
    if (target === null || inFlight.current) return
    inFlight.current = true
    setError(null); setBusy(true)
    setUnderlyingSymbol(target, symbol, dataDir)
      .then(() => { if (mounted.current) setEditing(false); onSaved() })
      .catch((e) => { if (mounted.current) setError(e instanceof ApiError ? e.message : String(e)) })
      .finally(() => { inFlight.current = false; if (mounted.current) setBusy(false) })
  }

  return (
    <td style={{ whiteSpace: 'nowrap' }}>
      <span style={{ fontWeight: 600 }}>{row.symbol ?? '—'}</span>
      {tag && <span className="sub"> {tag}</span>}
      {row.priced && <span title="Has prices" aria-label="priced"> ✓</span>}
      {key !== null && !editing && (
        <>
          {' '}
          <button type="button" className="seg"
                  onClick={() => { editKey.current = key; setText(row.symbol_source === 'manual' ? row.symbol ?? '' : ''); setError(null); setEditing(true) }}>
            Set symbol
          </button>
          {row.symbol_source === 'manual' && (
            <>
              {' '}
              <button type="button" className="seg" disabled={busy}
                      onClick={() => { editKey.current = key; save(null) }}>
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
          <button type="button" className="seg" disabled={busy || !text.trim()}
                  onClick={() => save(text.trim())}>
            {busy ? 'Saving…' : 'Save'}
          </button>{' '}
          <button type="button" className="seg" disabled={busy}
                  onClick={() => setEditing(false)}>Cancel</button>
        </>
      )}
      {error && <div role="alert" style={{ color: 'var(--neg)', whiteSpace: 'normal' }}>{error}</div>}
    </td>
  )
}
