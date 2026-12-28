import { useEffect, useState } from 'react'
import {
  ApiError, fetchTrades, recordTrade,
  type TradeRow,
} from '../api'
import { NeedsPortfolio } from '../components/NeedsPortfolio'

/** Mirrors `src/services/tickers.py`. Checked here only so a typo is caught
 *  before the round trip; the API stays the authority. */
// No lookahead on the server (pydantic), so the all-dots rule is part of this pattern here.
const TICKER = /^(?!\.+$)[A-Za-z0-9^=._-]{1,32}$/

/** A ledger shows exact amounts: `usd()` in lib.ts rounds to whole dollars,
 *  which would print a $12.50 fill as $13. */
const cents = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2,
})
const money = (n: number) => cents.format(n)

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
/** `YYYY-MM-DD` → `Dec 27, 2026`, read from the string's own parts. Going
 *  through `new Date(iso)` parses it as UTC midnight and shows the previous
 *  day in any timezone west of Greenwich. The year is kept: a ledger spans years. */
const tradeDate = (iso: string) => {
  const [y, m, d] = iso.split('-').map(Number)
  return `${MONTHS[m - 1]} ${d}, ${y}`
}

const today = () => {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** Newest first; trades on one day keep their entry order, latest entry on top. */
const newestFirst = (a: TradeRow, b: TradeRow) =>
  a.trade_date === b.trade_date ? b.trade_id - a.trade_id
    : a.trade_date < b.trade_date ? 1 : -1

const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

export function Trades(
  { dataDir, portfolio }: { dataDir: string; portfolio: string | null },
) {
  const [trades, setTrades] = useState<TradeRow[] | null>(null)
  const [loadError, setLoadError] = useState<ApiError | null>(null)

  const [ticker, setTicker] = useState('')
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [quantity, setQuantity] = useState('')
  const [price, setPrice] = useState('')
  const [date, setDate] = useState(today)
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  // The parent mounts this per dataset and portfolio (`key` in App.tsx), so a
  // scope change starts from empty state; nothing needs resetting here.
  useEffect(() => {
    if (!portfolio) return
    let live = true
    fetchTrades(portfolio, dataDir)
      .then((d) => live && setTrades(d.trades))
      .catch((e) => live && setLoadError(asError(e)))
    return () => { live = false }
  }, [dataDir, portfolio])

  if (!portfolio) return <NeedsPortfolio what="The trade ledger" />

  if (loadError) {
    return (
      <div className="card state">
        <h2>Can’t load trades</h2>
        <p>{loadError.status === 0 ? 'The API isn’t responding.' : loadError.message}</p>
        {loadError.status === 0 && (
          <p className="sub">Start it with <code>uv run invest-monitor serve</code>, then reload.</p>
        )}
      </div>
    )
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const t = ticker.trim().toUpperCase()
    const q = Number(quantity)
    const p = Number(price)
    if (!TICKER.test(t)) {
      setFormError('Ticker may use letters, digits and ^ = . _ - only (up to 32 characters).')
    } else if (!(q > 0)) {
      setFormError('Quantity must be greater than zero.')
    } else if (!(p > 0)) {
      setFormError('Price must be greater than zero.')
    } else if (!date) {
      setFormError('Pick a trade date.')
    } else {
      setFormError(null); setSubmitting(true)
      recordTrade(
        { portfolio_name: portfolio, ticker: t, side, quantity: q, trade_price: p, trade_date: date },
        dataDir,
      )
        .then((d) => { setTrades(d.trades); setTicker(''); setQuantity(''); setPrice('') })
        .catch((err) => setFormError(asError(err).message))
        .finally(() => setSubmitting(false))
    }
  }

  const rows = trades ? [...trades].sort(newestFirst) : null

  return (
    <div className="stack">
      <section className="card pad">
        <h2 className="h2">Record a trade — {portfolio}</h2>
        <form onSubmit={submit} noValidate>
          <div className="controls">
            <div className="field">
              <label htmlFor="t-ticker">Ticker</label>
              <input id="t-ticker" type="text" value={ticker} autoComplete="off"
                     style={{ textTransform: 'uppercase', width: 110 }}
                     onChange={(e) => setTicker(e.target.value)} />
            </div>
            <div className="field">
              <label id="t-side-label">Side</label>
              <div role="group" aria-labelledby="t-side-label" style={{ display: 'flex', gap: 6 }}>
                {(['BUY', 'SELL'] as const).map((s) => (
                  <button key={s} type="button" className="seg"
                          aria-pressed={side === s} onClick={() => setSide(s)}>
                    {s}
                  </button>
                ))}
              </div>
            </div>
            <div className="field">
              <label htmlFor="t-qty">Quantity</label>
              <input id="t-qty" type="number" inputMode="decimal" min={0} step="any"
                     value={quantity} onChange={(e) => setQuantity(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="t-price">Price</label>
              <input id="t-price" type="number" inputMode="decimal" min={0} step="any"
                     value={price} onChange={(e) => setPrice(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="t-date">Date</label>
              <input id="t-date" type="date" value={date} max={today()}
                     onChange={(e) => setDate(e.target.value)} />
            </div>
            <button type="submit" className="seg" aria-pressed="true"
                    disabled={submitting || trades === null}
                    style={{ alignSelf: 'flex-end' }}>
              {submitting ? 'Recording…' : 'Record trade'}
            </button>
          </div>
          {formError && (
            <p role="alert" style={{ color: 'var(--neg)', margin: '12px 0 0' }}>{formError}</p>
          )}
        </form>
        <div className="note" style={{ paddingTop: 12 }}>
          Recording adds to the ledger and updates the position: a buy blends into the
          average cost, a sell reduces the quantity. A ticker not yet in the security
          master is added as a Stock. Trades take effect in date order, so a back-dated
          trade is replayed in sequence; a sell larger than the quantity held, or a
          back-dated trade over a position imported with an opening balance, is refused.
        </div>
      </section>

      {rows === null && <div className="card skeleton" style={{ height: 220 }}
                             aria-busy="true" aria-label="Loading trades" />}

      {rows !== null && rows.length === 0 && (
        <div className="card state">
          <h2>No trades yet</h2>
          <p>{portfolio} has no recorded trades. Use the form above to add one.</p>
        </div>
      )}

      {rows !== null && rows.length > 0 && (
        <section className="card pad">
          <h2 className="h2">History — newest first</h2>
          <div className="tablescroll">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Ticker</th>
                  <th>Side</th>
                  <th className="r">Quantity</th>
                  <th className="r">Price</th>
                  <th className="r">Value</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.trade_id}>
                    <td>{tradeDate(r.trade_date)}</td>
                    <td style={{ fontWeight: 600 }}>{r.ticker}</td>
                    <td className={r.side === 'BUY' ? 'up' : 'down'}>{r.side}</td>
                    <td className="r num">{r.quantity.toLocaleString('en-US', { maximumFractionDigits: 6 })}</td>
                    <td className="r num">{money(r.trade_price)}</td>
                    <td className="r num">{money(r.quantity * r.trade_price)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="note" style={{ paddingTop: 12 }}>
            {rows.length} trade{rows.length === 1 ? '' : 's'}. Fees and currency aren’t
            recorded, and a trade doesn’t move cash.
          </div>
        </section>
      )}
    </div>
  )
}
