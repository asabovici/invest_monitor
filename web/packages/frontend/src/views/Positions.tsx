import { useEffect, useState } from 'react'
import {
  ApiError, ASSET_TYPES, addPosition, deletePosition, fetchAssets, fetchPortfolioDetail,
  updatePosition,
  type AssetRow, type PortfolioDetail, type PositionView,
} from '../api'
import { NeedsPortfolio } from '../components/NeedsPortfolio'

/** Mirrors `src/services/tickers.py`; the API stays the authority. */
// No lookahead on the server (pydantic), so the all-dots rule is part of this pattern here.
const TICKER = /^(?!\.+$)[A-Za-z0-9^=._-]{1,32}$/

/** Exact amounts: `usd()` in lib.ts rounds to whole dollars. */
const cents = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2,
})
const money = (n: number) => cents.format(n)

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

/** What a row's inputs hold while being edited, as typed text. */
interface Draft { quantity: string; cost: string }
const draftOf = (p: PositionView): Draft => ({
  quantity: String(p.quantity), cost: String(p.cost_basis_per_share),
})

export function Positions(
  { dataDir, portfolio }: { dataDir: string; portfolio: string | null },
) {
  const [detail, setDetail] = useState<PortfolioDetail | null>(null)
  const [assets, setAssets] = useState<AssetRow[] | null>(null)
  const [loadError, setLoadError] = useState<ApiError | null>(null)

  // Row editing: one request at a time, so `busy` is a single ticker.
  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<string | null>(null)
  const [rowError, setRowError] = useState<{ ticker: string; message: string } | null>(null)

  // Add form
  const [ticker, setTicker] = useState('')
  const [quantity, setQuantity] = useState('')
  const [cost, setCost] = useState('')
  const [name, setName] = useState('')
  const [assetType, setAssetType] = useState('Stock')
  const [sector, setSector] = useState('')
  const [adding, setAdding] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  // The parent mounts this per dataset and portfolio (`key` in App.tsx), so a
  // scope change starts from empty state; nothing needs resetting here.
  useEffect(() => {
    if (!portfolio) return
    let live = true
    Promise.all([fetchPortfolioDetail(portfolio, dataDir), fetchAssets(dataDir)])
      .then(([d, a]) => { if (live) { setDetail(d); setAssets(a.assets) } })
      .catch((e) => live && setLoadError(asError(e)))
    return () => { live = false }
  }, [dataDir, portfolio])

  if (!portfolio) return <NeedsPortfolio what="Positions" />

  if (loadError) {
    return (
      <div className="card state">
        <h2>Can’t load positions</h2>
        <p>{loadError.status === 0 ? 'The API isn’t responding.' : loadError.message}</p>
        {loadError.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }

  const known = (t: string) =>
    assets?.some((a) => a.ticker.toUpperCase() === t.toUpperCase()) ?? false
  const typed = ticker.trim().toUpperCase()
  // Only an unknown ticker needs describing; a known one is used as it is stored.
  const needsAsset = TICKER.test(typed) && assets !== null && !known(typed)

  const draftFor = (p: PositionView) => drafts[p.ticker] ?? draftOf(p)
  const setDraft = (p: PositionView, patch: Partial<Draft>) =>
    setDrafts((d) => ({ ...d, [p.ticker]: { ...draftFor(p), ...patch } }))
  const dirty = (p: PositionView) => {
    const d = draftFor(p)
    return Number(d.quantity) !== p.quantity || Number(d.cost) !== p.cost_basis_per_share
  }

  const applyDetail = (d: PortfolioDetail, clear: string) => {
    setDetail(d)
    setDrafts((all) => { const { [clear]: _gone, ...rest } = all; return rest })
  }

  const save = (p: PositionView) => {
    const d = draftFor(p)
    const q = Number(d.quantity)
    const c = Number(d.cost)
    if (!(q > 0)) {
      setRowError({ ticker: p.ticker, message: 'Quantity must be greater than zero. To remove the position, delete it.' })
    } else if (!(c >= 0)) {
      setRowError({ ticker: p.ticker, message: 'Cost per share can’t be negative.' })
    } else {
      setRowError(null); setBusy(p.ticker)
      updatePosition(portfolio, p.ticker, { quantity: q, cost_basis_per_share: c }, dataDir)
        .then((r) => applyDetail(r, p.ticker))
        .catch((e) => setRowError({ ticker: p.ticker, message: asError(e).message }))
        .finally(() => setBusy(null))
    }
  }

  const remove = (p: PositionView) => {
    if (confirming !== p.ticker) { setConfirming(p.ticker); setRowError(null); return }
    setConfirming(null); setRowError(null); setBusy(p.ticker)
    deletePosition(portfolio, p.ticker, dataDir)
      .then((r) => applyDetail(r, p.ticker))
      .catch((e) => setRowError({ ticker: p.ticker, message: asError(e).message }))
      .finally(() => setBusy(null))
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const q = Number(quantity)
    const c = Number(cost)
    if (!TICKER.test(typed)) {
      setFormError('Ticker may use letters, digits and ^ = . _ - only (up to 32 characters).')
    } else if (!(q > 0)) {
      setFormError('Quantity must be greater than zero.')
    } else if (cost.trim() === '' || !(c >= 0)) {
      setFormError('Enter the cost per share (zero or more).')
    } else if (needsAsset && !name.trim()) {
      setFormError(`${typed} isn’t in the security master yet: give it a name.`)
    } else {
      setFormError(null); setAdding(true)
      addPosition(portfolio, {
        ticker: typed, quantity: q, cost_basis_per_share: c,
        ...(needsAsset ? { name: name.trim(), asset_type: assetType, sector: sector.trim() } : {}),
      }, dataDir)
        .then(async (r) => {
          setDetail(r)
          setTicker(''); setQuantity(''); setCost(''); setName(''); setSector('')
          if (needsAsset) setAssets((await fetchAssets(dataDir)).assets)
        })
        .catch((err) => setFormError(asError(err).message))
        .finally(() => setAdding(false))
    }
  }

  const positions = detail?.positions ?? null
  const sorted = positions ? [...positions].sort((a, b) => a.ticker.localeCompare(b.ticker)) : null

  return (
    <div className="stack">
      <section className="card pad">
        <h2 className="h2">Add to {portfolio}</h2>
        <form onSubmit={submit} noValidate>
          <div className="controls">
            <div className="field">
              <label htmlFor="p-ticker">Ticker</label>
              <input id="p-ticker" type="text" value={ticker} autoComplete="off"
                     style={{ textTransform: 'uppercase', width: 110 }}
                     onChange={(e) => setTicker(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="p-qty">Quantity</label>
              <input id="p-qty" type="number" inputMode="decimal" min={0} step="any"
                     value={quantity} onChange={(e) => setQuantity(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="p-cost">Cost per share</label>
              <input id="p-cost" type="number" inputMode="decimal" min={0} step="any"
                     value={cost} onChange={(e) => setCost(e.target.value)} />
            </div>
            {needsAsset && (
              <>
                <div className="field">
                  <label htmlFor="p-name">Name</label>
                  <input id="p-name" type="text" value={name} autoComplete="off"
                         onChange={(e) => setName(e.target.value)} />
                </div>
                <div className="field">
                  <label htmlFor="p-type">Type</label>
                  <select id="p-type" value={assetType} onChange={(e) => setAssetType(e.target.value)}>
                    {ASSET_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="p-sector">Sector</label>
                  <input id="p-sector" type="text" value={sector} autoComplete="off"
                         onChange={(e) => setSector(e.target.value)} />
                </div>
              </>
            )}
            <button type="submit" className="seg" aria-pressed="true"
                    disabled={adding || detail === null || assets === null}
                    style={{ alignSelf: 'flex-end' }}>
              {adding ? 'Adding…' : 'Add position'}
            </button>
          </div>
          {needsAsset && (
            <p className="sub" style={{ margin: '12px 0 0' }}>
              {typed} isn’t in the security master, so it’s added there too. Income rate and
              payment frequency can be set later on the Security master screen.
            </p>
          )}
          {formError && (
            <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{formError}</p>
          )}
        </form>
      </section>

      {sorted === null && <div className="card skeleton" style={{ height: 220 }}
                               aria-busy="true" aria-label="Loading positions" />}

      {sorted !== null && sorted.length === 0 && (
        <div className="card state">
          <h2>No positions</h2>
          <p>{portfolio} holds nothing yet. Use the form above to add a position.</p>
        </div>
      )}

      {sorted !== null && sorted.length > 0 && (
        <section className="card pad">
          <h2 className="h2">Positions — {portfolio}</h2>
          <div className="tablescroll">
            <table>
              <thead>
                <tr>
                  <th>Ticker</th>
                  <th>Name</th>
                  <th>Type</th>
                  <th className="r">Quantity</th>
                  <th className="r">Cost per share</th>
                  <th className="r">Value at cost</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {sorted.map((p) => {
                  const d = draftFor(p)
                  const rowBusy = busy === p.ticker
                  const err = rowError?.ticker === p.ticker ? rowError.message : null
                  return (
                    <tr key={p.ticker}>
                      <td style={{ fontWeight: 600 }}>{p.ticker}</td>
                      <td>{p.name}</td>
                      <td>{p.asset_type}</td>
                      <td className="r">
                        <input type="number" inputMode="decimal" min={0} step="any" className="num"
                               aria-label={`${p.ticker} quantity`} style={{ width: 110, textAlign: 'right' }}
                               value={d.quantity} disabled={rowBusy}
                               onChange={(e) => setDraft(p, { quantity: e.target.value })} />
                      </td>
                      <td className="r">
                        <input type="number" inputMode="decimal" min={0} step="any" className="num"
                               aria-label={`${p.ticker} cost per share`} style={{ width: 110, textAlign: 'right' }}
                               value={d.cost} disabled={rowBusy}
                               onChange={(e) => setDraft(p, { cost: e.target.value })} />
                      </td>
                      <td className="r num">{money(p.quantity * p.cost_basis_per_share)}</td>
                      <td style={{ whiteSpace: 'nowrap' }}>
                        <button type="button" className="seg" aria-pressed="false"
                                disabled={busy !== null || !dirty(p)} onClick={() => save(p)}>
                          {rowBusy ? 'Saving…' : 'Save'}
                        </button>{' '}
                        <button type="button" className="seg" aria-pressed="false"
                                disabled={busy !== null}
                                onClick={() => remove(p)}
                                onBlur={() => setConfirming((c) => (c === p.ticker ? null : c))}>
                          {confirming === p.ticker ? 'Confirm delete' : 'Delete'}
                        </button>
                        {err && (
                          <div role="alert" style={{ color: 'var(--neg)', paddingTop: 6, whiteSpace: 'normal' }}>
                            {err}
                          </div>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <div className="note" style={{ paddingTop: 12 }}>
            Edits and adds here change the position only; they don’t create trades. A later
            back-dated trade in the same ticker is refused, because the ledger no longer
            accounts for what you hold. Use the Trades screen to record real buys and sells.
            Deleting a position leaves the asset in the security master.
          </div>
        </section>
      )}
    </div>
  )
}
