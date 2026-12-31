import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError, deleteFundHoldingsSnapshot, fetchFundHoldings, fetchFundHoldingsPage,
  refreshFundHoldings, uploadFundHoldingsCsv,
  type FundHoldingsList, type FundSnapshotInfo, type FundStatus, type HoldingRow,
  type HoldingsPage, type RefreshResult,
} from '../api'
import { usd } from '../lib'
import { SymbolCell } from './SymbolCell'

const PAGE = 100

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

const STATUS_LABEL: Record<string, string> = {
  ok: 'updated', unchanged: 'unchanged', not_found: 'not on EDGAR', error: 'failed',
}

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : '—')
const snapLabel = (s: FundSnapshotInfo) => `${s.source === 'edgar' ? 'EDGAR' : 'CSV'} · ${s.as_of_date}`
const snapKey = (s: FundSnapshotInfo) => `${s.source}|${s.as_of_date}`

/** Today as YYYY-MM-DD in the local zone, for the date input's default and ceiling. */
const todayIso = () => {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

function summarise(r: RefreshResult): string {
  const parts = [
    `${r.refreshed.length} updated`, `${r.unchanged.length} unchanged`,
    `${r.not_found.length} not on EDGAR`, `${r.failed.length} failed`,
  ]
  if (r.filled_identifiers.length) parts.push(`${r.filled_identifiers.length} identifiers filled`)
  return parts.join(', ')
}

function debtDetail(r: HoldingRow): string {
  const parts = [r.maturity_date, r.coupon !== null ? `${r.coupon}%` : null].filter(Boolean)
  return parts.length ? parts.join(' · ') : '—'
}

function UploadCard(
  { fund, dataDir, onUploaded }: { fund: FundStatus; dataDir: string; onUploaded: () => void },
) {
  const [csvText, setCsvText] = useState<string | null>(null)
  const [fileKey, setFileKey] = useState(0)
  const [asOf, setAsOf] = useState(todayIso)
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const today = todayIso()

  const pick = (file: File | undefined) => {
    setError(null); setDone(null)
    if (!file) { setCsvText(null); return }
    file.text().then(setCsvText).catch(() => setError('That file could not be read.'))
  }

  const upload = () => {
    if (csvText === null || inFlight.current) return
    if (!asOf) { setError('Pick the as-of date.'); return }
    if (asOf > today) { setError('The as-of date can’t be in the future.'); return }
    inFlight.current = true
    setError(null); setDone(null); setBusy(true)
    uploadFundHoldingsCsv(fund.ticker, asOf, csvText, dataDir)
      .then(() => {
        setDone(`Saved a snapshot as of ${asOf}.`)
        setCsvText(null); setFileKey((k) => k + 1)
        onUploaded()
      })
      .catch((e) => setError(asError(e).message))
      .finally(() => { inFlight.current = false; setBusy(false) })
  }

  return (
    <div style={{ paddingTop: 16 }}>
      <h3 className="h2">Upload vendor CSV</h3>
      <div className="controls">
        <div className="field">
          <label htmlFor="fh-csv">CSV file</label>
          <input id="fh-csv" key={fileKey} type="file" accept=".csv,text/csv" disabled={busy}
                 style={{ width: 260 }} onChange={(e) => pick(e.target.files?.[0])} />
        </div>
        <div className="field">
          <label htmlFor="fh-asof">As of</label>
          <input id="fh-asof" type="date" value={asOf} max={today} disabled={busy}
                 onChange={(e) => setAsOf(e.target.value)} />
        </div>
        <button type="button" className="seg" aria-pressed="true" style={{ alignSelf: 'flex-end' }}
                disabled={busy || csvText === null} onClick={upload}>
          {busy ? 'Uploading…' : 'Upload'}
        </button>
      </div>
      {error && <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{error}</p>}
      {done && <p className="sub" style={{ margin: '12px 0 0' }}>{done}</p>}
      <details style={{ paddingTop: 12 }}>
        <summary>Expected CSV format</summary>
        <p className="sub">
          The parser auto-detects common vendor layouts. It looks for columns matching:
        </p>
        <div className="tablescroll">
          <table>
            <thead><tr><th>Logical field</th><th>Common column names</th></tr></thead>
            <tbody>
              <tr><td>Ticker/symbol</td><td><code>Ticker</code>, <code>Symbol</code>, <code>ISIN</code>, <code>SEDOL</code></td></tr>
              <tr><td>Name</td><td><code>Name</code>, <code>Holding</code>, <code>Description</code>, <code>Security</code></td></tr>
              <tr><td>Weight</td><td><code>Weight (%)</code>, <code>% of fund</code>, <code>Weighting</code>, <code>Allocation</code></td></tr>
              <tr><td>Sector</td><td><code>Sector</code>, <code>Industry</code>, <code>GICS Sector</code></td></tr>
              <tr><td>Asset type</td><td><code>Asset Class</code>, <code>Type</code>, <code>Instrument</code></td></tr>
            </tbody>
          </table>
        </div>
        <p className="sub">
          iShares and Vanguard formats are detected automatically, including their metadata header rows.
        </p>
      </details>
    </div>
  )
}

function FundPanel(
  { fund, dataDir, onChanged }:
  { fund: FundStatus; dataDir: string; onChanged: () => Promise<void> },
) {
  const [selKey, setSelKey] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [loaded, setLoaded] = useState<{ key: string; page?: HoldingsPage; error?: ApiError } | null>(null)
  const [nonce, setNonce] = useState(0) // bumped when the stored rows may have changed under the same key
  const deleteInFlight = useRef(false)
  const [confirming, setConfirming] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const selected = fund.snapshots.find((s) => snapKey(s) === selKey) ?? fund.in_use
  const query = q.trim()
  const key = selected
    ? `${snapKey(selected)}|${selected.holdings}|${selected.filing_id ?? ''}|${query}|${offset}|${nonce}`
    : ''

  useEffect(() => {
    if (!selected) return
    let live = true
    // Debounce typing in the search box; a changed key cancels the pending fetch.
    const timer = setTimeout(() => {
      fetchFundHoldingsPage(fund.ticker, {
        asOf: selected.as_of_date, source: selected.source, q: query, offset, limit: PAGE,
      }, dataDir)
        .then((page) => live && setLoaded({ key, page }))
        .catch((e) => live && setLoaded({ key, error: asError(e) }))
    }, query ? 250 : 0)
    return () => { live = false; clearTimeout(timer) }
    // `selected` is derived from `key`'s inputs; `key` captures every change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, fund.ticker, dataDir])

  const loading = selected !== null && loaded?.key !== key
  const page = !loading && loaded?.page ? loaded.page : null
  const pageError = !loading ? loaded?.error ?? null : null

  const remove = (s: FundSnapshotInfo) => {
    if (deleteInFlight.current) return
    deleteInFlight.current = true
    setDeleteError(null); setDeleting(true)
    deleteFundHoldingsSnapshot(fund.ticker, s.as_of_date, s.source, dataDir)
      .then(async () => {
        setConfirming(null); setSelKey(null); setOffset(0); setNonce((n) => n + 1)
        await onChanged()
      })
      .catch((e) => setDeleteError(asError(e).message))
      .finally(() => { deleteInFlight.current = false; setDeleting(false) })
  }

  return (
    <section className="card pad">
      <h2 className="h2">{fund.ticker} — {fund.name}</h2>

      {fund.last_status === 'not_found' && (
        <p className="sub">
          Not found on EDGAR. If it’s a registered fund, set its EDGAR series id on the Security master.
        </p>
      )}

      <h3 className="h2">Snapshots</h3>
      {fund.snapshots.length === 0 ? (
        <p className="sub">No snapshots yet. Refresh from EDGAR or upload a vendor CSV.</p>
      ) : (
        <div className="tablescroll">
          <table>
            <thead><tr><th>Snapshot</th><th className="r">Holdings</th><th>Filing</th><th /></tr></thead>
            <tbody>
              {fund.snapshots.map((s) => {
                const k = snapKey(s)
                const isSel = selected !== null && snapKey(selected) === k
                return (
                  <tr key={k}>
                    <td>
                      <button type="button" className="seg" aria-pressed={isSel}
                              onClick={() => { setSelKey(k); setOffset(0) }}>
                        {snapLabel(s)}
                      </button>
                      {fund.in_use && snapKey(fund.in_use) === k && <span className="sub"> in use</span>}
                    </td>
                    <td className="r num">{s.holdings.toLocaleString('en-US')}</td>
                    <td className="sub">{s.filing_id ?? '—'}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {confirming === k ? (
                        <>
                          <button type="button" className="seg" aria-pressed="true" disabled={deleting}
                                  onClick={() => remove(s)}>
                            {deleting ? 'Deleting…' : 'Confirm delete'}
                          </button>{' '}
                          <button type="button" className="seg" aria-pressed="false" disabled={deleting}
                                  onClick={() => setConfirming(null)}>Cancel</button>
                        </>
                      ) : (
                        <button type="button" className="seg" aria-pressed="false" disabled={deleting}
                                onClick={() => { setDeleteError(null); setConfirming(k) }}>
                          Delete
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {deleteError && <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{deleteError}</p>}

      {selected && (
        <>
          <div className="controls" style={{ justifyContent: 'space-between', paddingTop: 16 }}>
            <h3 className="h2" style={{ margin: 0 }}>
              Holdings — {snapLabel(selected)}{page ? ` (${page.total.toLocaleString('en-US')})` : ''}
            </h3>
            <div className="field">
              <label htmlFor="fh-search">Search</label>
              <input id="fh-search" type="search" value={q} autoComplete="off"
                     placeholder="Ticker, ISIN or name"
                     onChange={(e) => { setQ(e.target.value); setOffset(0) }} />
            </div>
          </div>
          {loading && <div className="skeleton" style={{ height: 200 }} aria-busy="true"
                           aria-label="Loading holdings" />}
          {pageError && <p role="alert" style={{ color: 'var(--neg)' }}>{pageError.message}</p>}
          {page && (page.rows.length === 0 ? (
            <p className="sub">{query ? 'No holding matches that search.' : 'This snapshot has no holdings.'}</p>
          ) : (
            <>
              <div className="tablescroll">
                <table>
                  <thead>
                    <tr>
                      <th>Ticker</th><th>Symbol</th><th>Name</th><th>ISIN</th><th>Country</th><th>Category</th>
                      <th className="r">Weight</th><th className="r">Value</th><th>Maturity / coupon</th>
                    </tr>
                  </thead>
                  <tbody>
                    {page.rows.map((r, i) => (
                      <tr key={`${page.offset + i}`}>
                        <td style={{ fontWeight: 600 }}>{r.holding_ticker ?? '—'}</td>
                        <SymbolCell key={`${r.underlying_key ?? 'none'}:${r.symbol ?? ''}:${r.symbol_source ?? ''}`} row={r} dataDir={dataDir}
                                    onSaved={() => { setNonce((n) => n + 1); void onChanged() }} />
                        <td>{r.holding_name}</td>
                        <td>{r.isin ?? '—'}</td>
                        <td>{r.country ?? '—'}</td>
                        <td>{r.asset_category ?? '—'}</td>
                        <td className="r num">{Number.isFinite(r.weight) ? `${(r.weight * 100).toFixed(3)}%` : '—'}</td>
                        <td className="r num">{r.value_usd !== null ? usd(r.value_usd) : '—'}</td>
                        <td>{debtDetail(r)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="controls" style={{ paddingTop: 12 }}>
                <button type="button" className="seg" aria-pressed="false" disabled={offset === 0}
                        onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
                <span className="sub">
                  {(page.offset + 1).toLocaleString('en-US')}–{(page.offset + page.rows.length).toLocaleString('en-US')}
                  {' '}of {page.total.toLocaleString('en-US')}
                </span>
                <button type="button" className="seg" aria-pressed="false"
                        disabled={page.offset + page.rows.length >= page.total}
                        onClick={() => setOffset(offset + PAGE)}>Next</button>
              </div>
            </>
          ))}
        </>
      )}

      {fund.asset_type === '' ? (
        <p className="sub" style={{ paddingTop: 16 }}>Add it to the Security master to refresh or upload.</p>
      ) : (
        <UploadCard fund={fund} dataDir={dataDir} onUploaded={() => { setSelKey(null); setOffset(0); setNonce((n) => n + 1); void onChanged() }} />
      )}
    </section>
  )
}

export function FundHoldings({ dataDir }: { dataDir: string }) {
  const [data, setData] = useState<FundHoldingsList | null>(null)
  const [loadError, setLoadError] = useState<ApiError | null>(null)
  const [refreshing, setRefreshing] = useState<string | null>(null) // ticker, or '*' for all
  const inFlight = useRef(false) // a double-click lands before the state update renders
  const [result, setResult] = useState<RefreshResult | null>(null)
  const [refreshError, setRefreshError] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)

  // The parent mounts this per dataset (`key` in App.tsx), so a dataset switch
  // starts from empty state; nothing needs resetting here.
  useEffect(() => {
    let live = true
    fetchFundHoldings(dataDir)
      .then((d) => live && setData(d))
      .catch((e) => live && setLoadError(asError(e)))
    return () => { live = false }
  }, [dataDir])

  const reload = useCallback(async () => {
    try { setData(await fetchFundHoldings(dataDir)) } catch (e) { setRefreshError(asError(e).message) }
  }, [dataDir])

  if (loadError) {
    return (
      <div className="card state">
        <h2>Can’t load fund holdings</h2>
        <p>{loadError.status === 0 ? 'The API isn’t responding.' : loadError.message}</p>
        {loadError.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }
  if (data === null) {
    return <div className="card skeleton" style={{ height: 260 }} aria-busy="true"
                aria-label="Loading fund holdings" />
  }

  const run = (tickers: string[] | null) => {
    if (inFlight.current) return
    inFlight.current = true
    setRefreshing(tickers ? tickers[0] : '*'); setRefreshError(null); setResult(null)
    refreshFundHoldings(tickers, dataDir)
      .then(async (r) => { setResult(r); await reload() })
      .catch((e) => setRefreshError(asError(e).message))
      .finally(() => { inFlight.current = false; setRefreshing(null) })
  }

  const canRefresh = data.identity_set && refreshing === null
  const openFund = data.funds.find((f) => f.ticker === open) ?? null

  return (
    <div className="stack">
      {!data.identity_set && (
        <section className="card pad" role="status">
          Fetching from EDGAR needs <code>EDGAR_IDENTITY</code> in <code>.env</code> (your name and
          email; the SEC asks automated clients for one). Restart the API after adding it.
        </section>
      )}

      <section className="card pad">
        <div className="controls" style={{ justifyContent: 'space-between' }}>
          <h2 className="h2" style={{ margin: 0 }}>Fund holdings — {data.funds.length}</h2>
          <button type="button" className="seg" aria-pressed="true"
                  disabled={!canRefresh || data.funds.length === 0} onClick={() => run(null)}>
            {refreshing === '*' ? 'Refreshing…' : 'Refresh all'}
          </button>
        </div>

        {refreshError && (
          <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{refreshError}</p>
        )}
        {result && (
          <div role="status" style={{ paddingTop: 12 }}>
            <p style={{ margin: 0 }}>{summarise(result)}</p>
            {result.failed.length > 0 && (
              <ul style={{ margin: '6px 0 0', color: 'var(--neg)' }}>
                {result.failed.map((f) => <li key={f}>{f}</li>)}
              </ul>
            )}
          </div>
        )}

        {data.underlyings.total > 0 && (
          <p className="sub" style={{ paddingTop: 12, margin: 0 }}>
            {data.underlyings.priced.toLocaleString('en-US')} of {data.underlyings.total.toLocaleString('en-US')} underlyings priced
            {data.underlyings.last_priced_at && `, prices updated ${when(data.underlyings.last_priced_at)}`}
            {data.underlyings.priced === 0 && (
              <>. Run <code>invest-monitor underlyings update</code> to fill prices: the first fill takes several hours (Yahoo rate limits), and the command keeps going until it is done.</>
            )}
          </p>
        )}

        {data.funds.length === 0 ? (
          <p className="sub" style={{ paddingTop: 12 }}>
            No held funds yet. Add an ETF or fund to a portfolio first.
          </p>
        ) : (
          <div className="tablescroll">
            <table>
              <thead>
                <tr>
                  <th>Ticker</th><th>Name</th><th>In use</th><th className="r">Holdings</th>
                  <th className="r">% priced</th><th>Last refresh</th><th>Message</th><th />
                </tr>
              </thead>
              <tbody>
                {data.funds.map((f) => (
                  <tr key={f.ticker} onClick={() => setOpen(f.ticker === open ? null : f.ticker)}
                      style={{ cursor: 'pointer' }}
                      aria-selected={f.ticker === open}>
                    <td style={{ fontWeight: 600 }}>{f.ticker}</td>
                    <td>{f.name}</td>
                    <td>{f.in_use ? snapLabel(f.in_use) : '—'}</td>
                    <td className="r num">{f.in_use ? f.in_use.holdings.toLocaleString('en-US') : '—'}</td>
                    <td className="r num">{f.priced_pct !== null ? `${Math.floor(f.priced_pct * 100)}%` : '—'}</td>
                    <td>
                      {f.last_tried_at
                        ? `${when(f.last_tried_at)}${f.last_status ? ` · ${STATUS_LABEL[f.last_status]}` : ''}`
                        : '—'}
                    </td>
                    <td className="sub" style={{ whiteSpace: 'normal' }}>{f.last_message ?? '—'}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      {f.asset_type === '' ? (
                        <span className="sub">Add it to the Security master to refresh or upload</span>
                      ) : (
                        <button type="button" className="seg" aria-pressed="false" disabled={!canRefresh}
                                onClick={() => run([f.ticker])}>
                          {refreshing === f.ticker ? 'Refreshing…' : 'Refresh'}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {data.ambiguous.length > 0 && (
          <ul className="note" style={{ paddingTop: 12 }}>
            {data.ambiguous.map((a) => (
              <li key={a.ticker}>
                {a.ticker}: {a.isins.length} ISINs in fund holdings ({a.isins.join(', ')}), set it on the Security master
              </li>
            ))}
          </ul>
        )}
        <div className="note" style={{ paddingTop: 12 }}>
          Click a fund to see its snapshots and holdings, or to upload a vendor CSV.
        </div>
      </section>

      {openFund && <FundPanel key={openFund.ticker} fund={openFund} dataDir={dataDir} onChanged={reload} />}
    </div>
  )
}
