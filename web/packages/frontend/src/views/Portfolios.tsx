import { useEffect, useState } from 'react'
import {
  ApiError, createPortfolio, deletePortfolio, fetchPortfolios,
  type PortfolioSummary,
} from '../api'

/** Mirrors `_clean_name` in `src/services/portfolios.py`. Checked here only so a
 *  typo is caught before the round trip; the API stays the authority. */
function nameProblem(raw: string): string | null {
  const name = raw.trim()
  if (!name) return 'Give the portfolio a name.'
  if (name === '.' || name === '..') return '“.” and “..” can’t be used as a name.'
  // eslint-disable-next-line no-control-regex -- control characters are exactly what is refused
  if (/[/\\\u0000-\u001f\u007f]/.test(name)) return 'A name can’t contain / or \\ or control characters.'
  if (name.length > 64) return 'A name is limited to 64 characters.'
  return null
}

/** Exact amounts: `usd()` in lib.ts rounds to whole dollars. */
const cents = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2,
})

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

/** The hash the app routes on, built the way `App.tsx` builds it. */
const positionsHref = (name: string) => `#positions?${new URLSearchParams({ portfolio: name })}`

export function Portfolios(
  { dataDir, onChanged }: { dataDir: string; onChanged: (deleted?: string) => void },
) {
  const [list, setList] = useState<PortfolioSummary[] | null>(null)
  const [loadError, setLoadError] = useState<ApiError | null>(null)

  const [name, setName] = useState('')
  const [creating, setCreating] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [created, setCreated] = useState<string | null>(null)

  const [confirming, setConfirming] = useState<PortfolioSummary | null>(null)
  const [typed, setTyped] = useState('')
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  // The parent mounts this per dataset (`key` in App.tsx), so a dataset switch
  // starts from empty state; nothing needs resetting here.
  useEffect(() => {
    let live = true
    fetchPortfolios(dataDir)
      .then((ps) => live && setList(ps))
      .catch((e) => live && setLoadError(asError(e)))
    return () => { live = false }
  }, [dataDir])

  if (loadError) {
    return (
      <div className="card state">
        <h2>Can’t load portfolios</h2>
        <p>{loadError.status === 0 ? 'The API isn’t responding.' : loadError.message}</p>
        {loadError.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }

  const create = (e: React.FormEvent) => {
    e.preventDefault()
    const problem = nameProblem(name)
    if (problem) { setFormError(problem); return }
    const clean = name.trim()
    setFormError(null); setCreated(null); setCreating(true)
    createPortfolio(clean, dataDir)
      .then((d) => {
        // Update the list from the response rather than refetching it: a second
        // request that failed after the write had succeeded would report an error
        // for something that worked. `d.name` is the server's spelling (it
        // normalises accents), which is what the list and the link must use.
        setName(''); setCreated(d.name)
        setList((l) => [{ name: d.name, position_count: d.positions.length, total_cost: d.total_cost }, ...(l ?? [])])
        onChanged()
      })
      .catch((err) => setFormError(asError(err).message))
      .finally(() => setCreating(false))
  }

  const remove = (p: PortfolioSummary) => {
    setDeleteError(null); setDeleting(true)
    deletePortfolio(p.name, dataDir)
      .then(() => {
        setConfirming(null); setTyped('')
        setList((l) => (l ?? []).filter((x) => x.name !== p.name))
        onChanged(p.name)
      })
      .catch((err) => setDeleteError(asError(err).message))
      .finally(() => setDeleting(false))
  }

  return (
    <div className="stack">
      <section className="card pad">
        <h2 className="h2">New portfolio</h2>
        <form onSubmit={create} noValidate>
          <div className="controls">
            <div className="field">
              <label htmlFor="pf-name">Name</label>
              <input id="pf-name" type="text" value={name} autoComplete="off" maxLength={80}
                     onChange={(e) => setName(e.target.value)} />
            </div>
            <button type="submit" className="seg" aria-pressed="true"
                    disabled={creating || list === null} style={{ alignSelf: 'flex-end' }}>
              {creating ? 'Creating…' : 'Create portfolio'}
            </button>
          </div>
          {formError && (
            <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{formError}</p>
          )}
          {created && (
            <p className="sub" style={{ margin: '12px 0 0' }}>
              Created “{created}”. It’s empty, so the sidebar lists it once it holds a position.{' '}
              <a href={positionsHref(created)}>Add positions</a>
            </p>
          )}
        </form>
      </section>

      {list === null && <div className="card skeleton" style={{ height: 200 }}
                             aria-busy="true" aria-label="Loading portfolios" />}

      {list !== null && list.length === 0 && (
        <div className="card state">
          <h2>No portfolios</h2>
          <p>This dataset has none yet. Create one above.</p>
        </div>
      )}

      {list !== null && list.length > 0 && (
        <section className="card pad">
          <h2 className="h2">Portfolios — {list.length}</h2>
          <div className="tablescroll">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th className="r">Positions</th>
                  <th className="r">Cost</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {list.map((p) => (
                  <tr key={p.name}>
                    <td style={{ fontWeight: 600 }}>{p.name}</td>
                    <td className="r num">{p.position_count}</td>
                    <td className="r num">{cents.format(p.total_cost)}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <a href={positionsHref(p.name)}>Positions</a>{' '}
                      <button type="button" className="seg" aria-pressed="false"
                              disabled={deleting}
                              onClick={() => { setConfirming(p); setTyped(''); setDeleteError(null) }}>
                        Delete…
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="note" style={{ paddingTop: 12 }}>
            Empty portfolios are listed here but not in the sidebar. “Cost” is what was paid,
            not market value.
          </div>
        </section>
      )}

      {confirming && (
        <section className="card pad" role="alertdialog" aria-labelledby="pf-del-title"
                 style={{ borderColor: 'var(--neg)' }}>
          <h2 className="h2" id="pf-del-title">Delete “{confirming.name}”?</h2>
          <p style={{ margin: '0 0 8px' }}>
            This permanently removes, for {confirming.name}:
          </p>
          <ul style={{ margin: '0 0 8px', paddingLeft: 20 }}>
            <li>its {confirming.position_count} position{confirming.position_count === 1 ? '' : 's'}</li>
            <li>its whole trade history</li>
            <li>its group memberships</li>
            <li>its stored daily metrics and attribution</li>
          </ul>
          <p style={{ margin: '0 0 12px' }}>
            <strong>There is no backup and this cannot be undone.</strong> Assets in the
            security master are not touched. If you create a portfolio with this name later,
            it starts empty.
          </p>
          <div className="controls">
            <div className="field">
              <label htmlFor="pf-del-name">Type the portfolio’s name to confirm</label>
              {/* autoFocus also scrolls the panel into view; on a long list it
                  renders below the table and would otherwise look like nothing happened. */}
              <input id="pf-del-name" type="text" value={typed} autoComplete="off" autoFocus
                     placeholder={confirming.name} disabled={deleting}
                     onChange={(e) => setTyped(e.target.value)} />
            </div>
            <button type="button" className="seg" aria-pressed="true"
                    disabled={deleting || typed !== confirming.name}
                    style={{ alignSelf: 'flex-end' }} onClick={() => remove(confirming)}>
              {deleting ? 'Deleting…' : 'Delete permanently'}
            </button>
            <button type="button" className="seg" aria-pressed="false" disabled={deleting}
                    style={{ alignSelf: 'flex-end' }}
                    onClick={() => { setConfirming(null); setTyped(''); setDeleteError(null) }}>
              Cancel
            </button>
          </div>
          {deleteError && (
            <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{deleteError}</p>
          )}
        </section>
      )}
    </div>
  )
}
