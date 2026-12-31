import { useEffect, useMemo, useState } from 'react'
import {
  ApiError, ASSET_TYPES, PAYMENT_FREQUENCIES, createAsset, fetchAssets, updateAsset,
  type AssetRow, type UpdateAssetBody,
} from '../api'

/** Mirrors `src/services/tickers.py`; the API stays the authority. */
// No lookahead on the server (pydantic), so the all-dots rule is part of this pattern here.
const TICKER = /^(?!\.+$)[A-Za-z0-9^=._-]{1,32}$/

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

const FREQUENCY_LABEL: Record<number, string> = { 1: 'Annual', 2: 'Semi-annual', 4: 'Quarterly', 12: 'Monthly' }

/** Income rate means different things by type, as in Streamlit. */
const PER_SHARE = new Set(['Stock', 'ETF', 'Fund', 'Crypto'])
const rateUnit = (type: string) =>
  PER_SHARE.has(type) ? '$ per share per payment' : 'annual %'

interface Draft {
  name: string; asset_type: string; currency: string; sector: string
  income_rate: string; payment_frequency: string
  cusip: string; isin: string; edgar_id: string
}

/** Only ETF and Fund rows carry an EDGAR series id. */
const EDGAR_TYPES = new Set(['ETF', 'Fund'])

/** Client-side shape checks; the server stays the authority for check digits. */
function idProblem(cusip: string, isin: string): string | null {
  if (cusip && cusip.length !== 9) return 'A CUSIP is 9 characters.'
  if (isin && isin.length !== 12) return 'An ISIN is 12 characters.'
  return null
}
const draftOf = (a: AssetRow): Draft => ({
  name: a.name, asset_type: a.asset_type, currency: a.currency, sector: a.sector,
  income_rate: String(a.income_rate), payment_frequency: String(a.payment_frequency),
  cusip: a.cusip ?? '', isin: a.isin ?? '', edgar_id: a.edgar_id ?? '',
})

/** Only the fields that differ from what is stored, so an edit sends what changed. */
function changes(a: AssetRow, d: Draft): UpdateAssetBody {
  const out: UpdateAssetBody = {}
  if (d.name.trim() !== a.name) out.name = d.name.trim()
  if (d.asset_type !== a.asset_type) out.asset_type = d.asset_type
  if (d.currency.trim() !== a.currency) out.currency = d.currency.trim()
  if (d.sector.trim() !== a.sector) out.sector = d.sector.trim()
  if (Number(d.income_rate) !== a.income_rate) out.income_rate = Number(d.income_rate)
  if (Number(d.payment_frequency) !== a.payment_frequency) out.payment_frequency = Number(d.payment_frequency)
  // A cleared field goes as "", which the API reads as "unset".
  if (d.cusip.trim() !== (a.cusip ?? '')) out.cusip = d.cusip.trim()
  if (d.isin.trim() !== (a.isin ?? '')) out.isin = d.isin.trim()
  if (EDGAR_TYPES.has(d.asset_type)) {
    if (d.edgar_id.trim() !== (a.edgar_id ?? '')) out.edgar_id = d.edgar_id.trim()
  } else if (a.edgar_id) {
    out.edgar_id = '' // a type that carries no EDGAR id must not keep a stored one
  }
  return out
}

export function SecurityMaster({ dataDir }: { dataDir: string }) {
  const [assets, setAssets] = useState<AssetRow[] | null>(null)
  const [loadError, setLoadError] = useState<ApiError | null>(null)
  const [search, setSearch] = useState('')

  const [drafts, setDrafts] = useState<Record<string, Draft>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [rowError, setRowError] = useState<{ ticker: string; message: string } | null>(null)

  const [ticker, setTicker] = useState('')
  const [name, setName] = useState('')
  const [assetType, setAssetType] = useState('Stock')
  const [currency, setCurrency] = useState('USD')
  const [sector, setSector] = useState('')
  const [rate, setRate] = useState('0')
  const [frequency, setFrequency] = useState('1')
  const [cusip, setCusip] = useState('')
  const [isin, setIsin] = useState('')
  const [edgarId, setEdgarId] = useState('')
  const [adding, setAdding] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  // The parent mounts this per dataset (`key` in App.tsx), so a dataset switch
  // starts from empty state; nothing needs resetting here.
  useEffect(() => {
    let live = true
    fetchAssets(dataDir)
      .then((d) => live && setAssets(d.assets))
      .catch((e) => live && setLoadError(asError(e)))
    return () => { live = false }
  }, [dataDir])

  const shown = useMemo(() => {
    if (!assets) return null
    const q = search.trim().toLowerCase()
    return q
      ? assets.filter((a) => a.ticker.toLowerCase().includes(q) || a.name.toLowerCase().includes(q))
      : assets
  }, [assets, search])

  if (loadError) {
    return (
      <div className="card state">
        <h2>Can’t load the security master</h2>
        <p>{loadError.status === 0 ? 'The API isn’t responding.' : loadError.message}</p>
        {loadError.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }

  const draftFor = (a: AssetRow) => drafts[a.ticker] ?? draftOf(a)
  const setDraft = (a: AssetRow, patch: Partial<Draft>) =>
    setDrafts((d) => ({ ...d, [a.ticker]: { ...draftFor(a), ...patch } }))

  const replaceRow = (row: AssetRow) => {
    setAssets((all) => (all ? all.map((a) => (a.ticker === row.ticker ? row : a)) : all))
    setDrafts((all) => { const { [row.ticker]: _gone, ...rest } = all; return rest })
  }

  const save = (a: AssetRow) => {
    const d = draftFor(a)
    const fail = (message: string) => setRowError({ ticker: a.ticker, message })
    const rateNum = Number(d.income_rate)
    if (!d.name.trim()) return fail('A name is required.')
    if (!d.currency.trim()) return fail('A currency is required.')
    if (d.income_rate.trim() === '' || !(rateNum >= 0 && rateNum <= 10000)) {
      return fail('Income rate must be between 0 and 10,000.')
    }
    const body = changes(a, d)
    // Only identifiers that changed are checked, so a stored value never blocks an unrelated edit.
    const problem = idProblem(body.cusip ?? '', body.isin ?? '')
    if (problem) return fail(problem)
    if (Object.keys(body).length === 0) return
    setRowError(null); setBusy(a.ticker)
    updateAsset(a.ticker, body, dataDir)
      .then(replaceRow)
      .catch((e) => fail(asError(e).message))
      .finally(() => setBusy(null))
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const t = ticker.trim().toUpperCase()
    const r = Number(rate)
    const idError = idProblem(cusip.trim(), isin.trim())
    if (!TICKER.test(t)) {
      setFormError('Ticker may use letters, digits and ^ = . _ - only (up to 32 characters).')
    } else if (!name.trim()) {
      setFormError('A name is required.')
    } else if (!currency.trim()) {
      setFormError('A currency is required.')
    } else if (rate.trim() === '' || !(r >= 0 && r <= 10000)) {
      setFormError('Income rate must be between 0 and 10,000.')
    } else if (idError) {
      setFormError(idError)
    } else {
      setFormError(null); setAdding(true)
      createAsset({
        ticker: t, name: name.trim(), asset_type: assetType, currency: currency.trim(),
        sector: sector.trim(), income_rate: r, payment_frequency: Number(frequency),
        ...(cusip.trim() ? { cusip: cusip.trim() } : {}),
        ...(isin.trim() ? { isin: isin.trim() } : {}),
        ...(edgarId.trim() && EDGAR_TYPES.has(assetType) ? { edgar_id: edgarId.trim() } : {}),
      }, dataDir)
        .then((row) => {
          setAssets((all) => [...(all ?? []), row].sort((a, b) => a.ticker.localeCompare(b.ticker)))
          setTicker(''); setName(''); setSector(''); setRate('0'); setFrequency('1')
          setCusip(''); setIsin(''); setEdgarId('')
        })
        .catch((err) => setFormError(asError(err).message))
        .finally(() => setAdding(false))
    }
  }

  return (
    <div className="stack">
      <section className="card pad">
        <h2 className="h2">Add an asset</h2>
        <form onSubmit={submit} noValidate>
          <div className="controls">
            <div className="field">
              <label htmlFor="a-ticker">Ticker</label>
              <input id="a-ticker" type="text" value={ticker} autoComplete="off"
                     style={{ textTransform: 'uppercase', width: 110 }}
                     onChange={(e) => setTicker(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="a-name">Name</label>
              <input id="a-name" type="text" value={name} autoComplete="off"
                     onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="a-type">Type</label>
              <select id="a-type" value={assetType} onChange={(e) => setAssetType(e.target.value)}>
                {ASSET_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="a-currency">Currency</label>
              <input id="a-currency" type="text" value={currency} autoComplete="off"
                     style={{ width: 70 }} onChange={(e) => setCurrency(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="a-sector">Sector</label>
              <input id="a-sector" type="text" value={sector} autoComplete="off"
                     onChange={(e) => setSector(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="a-rate">Income rate ({rateUnit(assetType)})</label>
              <input id="a-rate" type="number" inputMode="decimal" min={0} max={10000} step="any"
                     value={rate} onChange={(e) => setRate(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="a-freq">Pays</label>
              <select id="a-freq" value={frequency} onChange={(e) => setFrequency(e.target.value)}>
                {PAYMENT_FREQUENCIES.map((f) => <option key={f} value={f}>{FREQUENCY_LABEL[f]}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="a-cusip">CUSIP</label>
              <input id="a-cusip" type="text" value={cusip} autoComplete="off" maxLength={9}
                     style={{ width: 110 }} onChange={(e) => setCusip(e.target.value.toUpperCase())} />
            </div>
            <div className="field">
              <label htmlFor="a-isin">ISIN</label>
              <input id="a-isin" type="text" value={isin} autoComplete="off" maxLength={12}
                     style={{ width: 130 }} onChange={(e) => setIsin(e.target.value.toUpperCase())} />
            </div>
            {EDGAR_TYPES.has(assetType) && (
              <div className="field">
                <label htmlFor="a-edgar">EDGAR id</label>
                <input id="a-edgar" type="text" value={edgarId} autoComplete="off"
                       style={{ width: 110 }} onChange={(e) => setEdgarId(e.target.value.toUpperCase())} />
              </div>
            )}
            <button type="submit" className="seg" aria-pressed="true"
                    disabled={adding || assets === null} style={{ alignSelf: 'flex-end' }}>
              {adding ? 'Adding…' : 'Add asset'}
            </button>
          </div>
          {formError && (
            <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{formError}</p>
          )}
        </form>
      </section>

      {shown === null && <div className="card skeleton" style={{ height: 260 }}
                              aria-busy="true" aria-label="Loading the security master" />}

      {shown !== null && (
        <section className="card pad">
          <div className="controls" style={{ justifyContent: 'space-between' }}>
            <h2 className="h2" style={{ margin: 0 }}>
              Security master — {shown.length}{assets && shown.length !== assets.length ? ` of ${assets.length}` : ''}
            </h2>
            <div className="field">
              <label htmlFor="a-search">Search</label>
              <input id="a-search" type="search" value={search} autoComplete="off"
                     placeholder="Ticker or name" onChange={(e) => setSearch(e.target.value)} />
            </div>
          </div>

          {shown.length === 0 ? (
            <p className="sub" style={{ paddingTop: 12 }}>
              {assets && assets.length > 0 ? 'No asset matches that search.' : 'No assets yet. Add one above.'}
            </p>
          ) : (
            <div className="tablescroll">
              <table>
                <thead>
                  <tr>
                    <th>Ticker</th><th>Name</th><th>Type</th><th>Currency</th>
                    <th>Sector</th><th className="r">Income rate</th><th>Pays</th><th>CUSIP</th><th>ISIN</th><th>EDGAR id</th><th />
                  </tr>
                </thead>
                <tbody>
                  {shown.map((a) => {
                    const d = draftFor(a)
                    const rowBusy = busy === a.ticker
                    const err = rowError?.ticker === a.ticker ? rowError.message : null
                    const edited = Object.keys(changes(a, d)).length > 0
                    return (
                      <tr key={a.ticker}>
                        <td style={{ fontWeight: 600 }}>{a.ticker}</td>
                        <td><input type="text" aria-label={`${a.ticker} name`} value={d.name}
                                   disabled={rowBusy} style={{ minWidth: 160 }}
                                   onChange={(e) => setDraft(a, { name: e.target.value })} /></td>
                        <td>
                          <select aria-label={`${a.ticker} type`} value={d.asset_type} disabled={rowBusy}
                                  onChange={(e) => setDraft(a, { asset_type: e.target.value })}>
                            {ASSET_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                          </select>
                        </td>
                        <td><input type="text" aria-label={`${a.ticker} currency`} value={d.currency}
                                   disabled={rowBusy} style={{ width: 64 }}
                                   onChange={(e) => setDraft(a, { currency: e.target.value })} /></td>
                        <td><input type="text" aria-label={`${a.ticker} sector`} value={d.sector}
                                   disabled={rowBusy} style={{ minWidth: 120 }}
                                   onChange={(e) => setDraft(a, { sector: e.target.value })} /></td>
                        <td className="r">
                          <input type="number" inputMode="decimal" min={0} max={10000} step="any"
                                 className="num" aria-label={`${a.ticker} income rate`}
                                 title={rateUnit(d.asset_type)} style={{ width: 96, textAlign: 'right' }}
                                 value={d.income_rate} disabled={rowBusy}
                                 onChange={(e) => setDraft(a, { income_rate: e.target.value })} />
                          <div className="sub" style={{ fontSize: 11 }}>{rateUnit(d.asset_type)}</div>
                        </td>
                        <td>
                          <select aria-label={`${a.ticker} payment frequency`} value={d.payment_frequency}
                                  disabled={rowBusy}
                                  onChange={(e) => setDraft(a, { payment_frequency: e.target.value })}>
                            {PAYMENT_FREQUENCIES.map((f) => <option key={f} value={f}>{FREQUENCY_LABEL[f]}</option>)}
                          </select>
                        </td>
                        <td><input type="text" aria-label={`${a.ticker} CUSIP`} value={d.cusip}
                                   disabled={rowBusy} maxLength={9} style={{ width: 100 }}
                                   onChange={(e) => setDraft(a, { cusip: e.target.value.toUpperCase() })} /></td>
                        <td><input type="text" aria-label={`${a.ticker} ISIN`} value={d.isin}
                                   disabled={rowBusy} maxLength={12} style={{ width: 120 }}
                                   onChange={(e) => setDraft(a, { isin: e.target.value.toUpperCase() })} /></td>
                        <td>
                          {EDGAR_TYPES.has(d.asset_type) ? (
                            <input type="text" aria-label={`${a.ticker} EDGAR id`} value={d.edgar_id}
                                   disabled={rowBusy} style={{ width: 100 }}
                                   onChange={(e) => setDraft(a, { edgar_id: e.target.value.toUpperCase() })} />
                          ) : '—'}
                        </td>
                        <td style={{ whiteSpace: 'nowrap' }}>
                          <button type="button" className="seg" aria-pressed="false"
                                  disabled={busy !== null || !edited} onClick={() => save(a)}>
                            {rowBusy ? 'Saving…' : 'Save'}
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
          )}
          <div className="note" style={{ paddingTop: 12 }}>
            The security master describes assets; positions and trades refer to them by
            ticker, so assets can’t be deleted here. Income rate is dollars per share per
            payment for Stock, ETF, Fund and Crypto, and an annual percent for Bond, CD and
            Cash. Editing an asset doesn’t change a composite fund’s constituents.
          </div>
        </section>
      )}
    </div>
  )
}
