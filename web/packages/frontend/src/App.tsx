import { Fragment, useCallback, useEffect, useState, type ReactNode } from 'react'
import { ApiError, fetchGroups, fetchPortfolios, resetDemo, type GroupInfo } from './api'
import { Attribution } from './views/Attribution'
import { Correlation } from './views/Correlation'
import { Dashboard } from './views/Dashboard'
import { Exposure } from './views/Exposure'
import { FundHoldings } from './views/FundHoldings'
import { Groups } from './views/Groups'
import { Holdings } from './views/Holdings'
import { Income } from './views/Income'
import { Performance } from './views/Performance'
import { Portfolios } from './views/Portfolios'
import { Positions } from './views/Positions'
import { Prices } from './views/Prices'
import { Projection } from './views/Projection'
import { Retirement } from './views/Retirement'
import { Risk } from './views/Risk'
import { SecurityMaster } from './views/SecurityMaster'
import { Stress } from './views/Stress'
import { Trades } from './views/Trades'

type View =
  | 'dashboard' | 'holdings' | 'performance' | 'prices' | 'attribution'
  | 'exposure' | 'risk' | 'correlation' | 'stress' | 'projection' | 'retirement' | 'income' | 'trades' | 'positions' | 'securities' | 'funds' | 'portfolios' | 'groups'

const VIEWS: View[] = [
  'dashboard', 'holdings', 'performance', 'prices', 'attribution', 'exposure', 'risk',
  'correlation', 'stress', 'projection', 'retirement', 'income', 'trades', 'positions', 'securities', 'funds', 'portfolios', 'groups',
]

/** The scope is one portfolio, one group, or neither (every portfolio — the
 *  default, and what the API serves when both params are absent). At most one
 *  of `portfolio` and `group` is set; the API refuses both. */
interface Route { view: View; portfolio: string | null; group: string | null }

const ALL = { portfolio: null, group: null }

const routeFromHash = (): Route => {
  const raw = window.location.hash.replace(/^#\/?/, '')
  const cut = raw.indexOf('?')
  const head = cut === -1 ? raw : raw.slice(0, cut)
  const params = new URLSearchParams(cut === -1 ? '' : raw.slice(cut + 1))
  const portfolio = params.get('portfolio') || null
  return {
    view: (VIEWS as string[]).includes(head) ? (head as View) : 'dashboard',
    portfolio,
    // A hand-edited link carrying both is read as the portfolio scope.
    group: portfolio ? null : params.get('group') || null,
  }
}

const hashFor = ({ view, portfolio, group }: Route): string =>
  portfolio ? `${view}?${new URLSearchParams({ portfolio })}`
    : group ? `${view}?${new URLSearchParams({ group })}`
    : view

/** Keeps view *and* scope in the URL hash, so a scoped screen is as
 *  deep-linkable as an unscoped one and Back steps through both. */
function useHashRoute() {
  const [route, setRoute] = useState<Route>(routeFromHash)
  useEffect(() => {
    const sync = () => setRoute(routeFromHash())
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [])
  const go = useCallback((next: Route) => {
    window.location.hash = hashFor(next)
    setRoute(next)
  }, [])
  return [route, go] as const
}

const NAV: { id: View; label: string; icon: ReactNode }[] = [
  { id: 'dashboard', label: 'Dashboard', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="3" y="3" width="7" height="9" /><rect x="14" y="3" width="7" height="5" />
      <rect x="14" y="12" width="7" height="9" /><rect x="3" y="16" width="7" height="5" />
    </svg>) },
  { id: 'holdings', label: 'Holdings', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M3 3v18h18" /><path d="M7 14l4-4 3 3 5-6" />
    </svg>) },
  { id: 'performance', label: 'Performance', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M3 17l5-6 4 4 4-7 5 5" /><path d="M3 21h18" />
    </svg>) },
  { id: 'prices', label: 'Prices', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M3 3v18h18" /><path d="M7 15l3-5 3 3 4-7" /><path d="M7 19v-2M11 19v-4M15 19v-3M19 19v-6" />
    </svg>) },
  { id: 'attribution', label: 'Attribution', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
    </svg>) },
  { id: 'exposure', label: 'Exposure', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <circle cx="12" cy="12" r="9" /><path d="M12 3v9l6.5 6.5" />
    </svg>) },
  { id: 'risk', label: 'Risk', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M12 3l9 16H3z" /><path d="M12 10v4M12 17h.01" />
    </svg>) },
  { id: 'correlation', label: 'Correlation', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="3" y="3" width="7" height="7" /><rect x="14" y="3" width="7" height="7" />
      <rect x="3" y="14" width="7" height="7" /><rect x="14" y="14" width="7" height="7" />
    </svg>) },
  { id: 'stress', label: 'Stress test', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M13 2L4 14h7l-1 8 9-12h-7z" />
    </svg>) },
  { id: 'projection', label: 'Projection', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M3 18c4-10 14-10 18 0" /><path d="M3 21h18" /><circle cx="21" cy="18" r="1.6" />
    </svg>) },
  { id: 'retirement', label: 'Retirement', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M3 20V9l6 5 4-8 4 6 4-3v11z" /><path d="M13 6v14" strokeDasharray="2 2" />
    </svg>) },
  { id: 'income', label: 'Income', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <circle cx="12" cy="12" r="9" /><path d="M12 7v10M9.5 9.5h5M9.5 14.5h5" />
    </svg>) },
  { id: 'trades', label: 'Trades', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M4 8h13M13 4l4 4-4 4" /><path d="M20 16H7M11 12l-4 4 4 4" />
    </svg>) },
  { id: 'positions', label: 'Positions', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M4 20h4V10H4zM10 20h4V4h-4zM16 20h4v-7h-4z" />
    </svg>) },
  { id: 'securities', label: 'Security master', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 8h8M8 12h8M8 16h5" />
    </svg>) },
  { id: 'funds', label: 'Fund holdings', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M12 3a9 9 0 109 9h-9z" /><path d="M15 3.5A9 9 0 0120.5 9H15z" />
    </svg>) },
  { id: 'portfolios', label: 'Portfolios', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M3 7h18v12H3zM9 7V5h6v2" /><path d="M3 12h18" />
    </svg>) },
  { id: 'groups', label: 'Groups', icon: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M3 12l9-9h8v8l-9 9z" /><circle cx="15.5" cy="8.5" r="1.2" />
    </svg>) },
]

const TITLES: Record<View, string> = {
  dashboard: 'Portfolio', holdings: 'Holdings', performance: 'Performance', prices: 'Prices',
  attribution: 'Attribution', exposure: 'Exposure', risk: 'Risk',
  correlation: 'Correlation', stress: 'Stress test', projection: 'Projection', retirement: 'Retirement', income: 'Income',
  trades: 'Trades', positions: 'Positions', securities: 'Security master', funds: 'Fund holdings',
  portfolios: 'Portfolios', groups: 'Groups',
}

const AllIcon = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18" />
  </svg>
)
const GroupIcon = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M3 9h12v10H3z" /><path d="M7 9V5h14v10h-6" />
  </svg>
)
const OneIcon = (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M3 7h18v12H3z" /><path d="M8 7V5h8v2" />
  </svg>
)

export default function App() {
  const [route, go] = useHashRoute()
  const [dataDir, setDataDir] = useState('data')
  const [names, setNames] = useState<string[]>([])
  const [groups, setGroups] = useState<GroupInfo[]>([])
  // Bumped after a portfolio is created or deleted so the rail list is fetched again.
  const [railTick, setRailTick] = useState(0)
  // Every portfolio in the dataset, empty ones included: a demo with none
  // offers "Set up" instead of "Reset". null until the list arrives.
  const [portfolioCount, setPortfolioCount] = useState<number | null>(null)
  // Bumped after a demo reset so every screen remounts and fetches again.
  const [resetTick, setResetTick] = useState(0)
  const [demoPhase, setDemoPhase] = useState<'idle' | 'confirm' | 'running'>('idle')
  const [demoError, setDemoError] = useState<string | null>(null)

  // The rail's list comes from the cheap listing endpoint — no price reads,
  // so populating the selector costs nothing even on a scoped deep link.
  //
  // Empty portfolios are left out: the live dataset has six of them, and
  // scoping to one shows $0 on the Dashboard and a 400 on the other three
  // screens. They still resolve if linked to directly — this only decides
  // what the selector offers.
  useEffect(() => {
    let live = true
    fetchPortfolios(dataDir)
      .then((ps) => {
        if (!live) return
        setNames(ps.filter((p) => p.position_count > 0).map((p) => p.name))
        setPortfolioCount(ps.length)
      })
      .catch(() => {
        if (!live) return
        setNames([])
        setPortfolioCount(null)
      })
    fetchGroups(dataDir)
      .then((gs) => live && setGroups(gs))
      .catch(() => live && setGroups([]))
    return () => { live = false }
  }, [dataDir, railTick])

  // A group is offered only if it has a non-empty member, for the same reason
  // empty portfolios are left out: it would show $0 and a 400 elsewhere.
  const railGroups = groups.filter((g) => g.members.some((m) => names.includes(m)))

  // A scope from one dataset rarely names a portfolio in the other, and a
  // stale name is a 404 on every screen. Switching datasets resets to All.
  const switchDataset = (dir: string) => {
    setDataDir(dir)
    setDemoPhase('idle')
    setDemoError(null)
    if (route.portfolio || route.group) go({ view: route.view, ...ALL })
  }

  // After a create or delete on the Portfolios screen: refetch the rail, and if
  // the portfolio just deleted was the current scope, fall back to All (a stale
  // name would be a 404 on every scoped screen).
  const portfoliosChanged = (deleted?: string) => {
    setRailTick((t) => t + 1)
    // Read the route as it is now, not as it was when the request started: if
    // you moved to another screen during the delete, reset only the scope and
    // stay where you are.
    const now = routeFromHash()
    if (deleted && deleted === now.portfolio) go({ view: now.view, ...ALL })
  }

  // After any change on the Groups screen: refetch the rail (membership decides
  // which groups it offers), and leave a deleted group's scope for All.
  const groupsChanged = (deleted?: string) => {
    setRailTick((t) => t + 1)
    const now = routeFromHash()
    if (deleted && deleted === now.group) go({ view: now.view, ...ALL })
  }

  // Reset (or first set up) the demo. Only the button writes; switching to
  // Demo never does. Afterwards the scope goes back to All (a portfolio or
  // group you added is gone), the rail is refetched and every screen remounts.
  const runDemoReset = async () => {
    setDemoPhase('running')
    setDemoError(null)
    try {
      await resetDemo()
      const now = routeFromHash()
      if (now.portfolio || now.group) go({ view: now.view, ...ALL })
      setRailTick((t) => t + 1)
      setResetTick((t) => t + 1)
    } catch (e) {
      setDemoError(e instanceof ApiError && e.status === 0
        ? 'The API isn’t responding. Start it with invest-monitor serve.'
        : e instanceof Error ? e.message : String(e))
    } finally {
      setDemoPhase('idle')
    }
  }
  const demoEmpty = portfolioCount === 0

  const scope = route.portfolio
  const group = route.group
  const props = { dataDir, portfolio: scope, group }
  const groupInfo = group ? groups.find((g) => g.name === group) : undefined
  const chip = scope ?? (group
    ? `Group: ${group}${groupInfo ? ` (${groupInfo.member_count})` : ''}`
    : 'All portfolios')

  return (
    <div className="shell">
      <aside className="rail">
        <div className="brand"><b>Invest</b><span>Monitor</span></div>
        <nav className="nav" aria-label="Main">
          {NAV.map((n) => (
            <button key={n.id} onClick={() => go({ view: n.id, portfolio: scope, group })}
                    aria-current={route.view === n.id ? 'page' : undefined}>
              {n.icon}{n.label}
            </button>
          ))}

          <div className="navlabel">Scope</div>
          <button onClick={() => go({ view: route.view, ...ALL })}
                  aria-current={scope === null && group === null ? 'page' : undefined}>
            {AllIcon}All portfolios
          </button>
          {names.map((name) => (
            <button key={name} onClick={() => go({ view: route.view, portfolio: name, group: null })}
                    aria-current={scope === name ? 'page' : undefined}>
              {OneIcon}{name}
            </button>
          ))}

          {railGroups.length > 0 && <div className="navlabel">Groups</div>}
          {railGroups.map((g) => (
            <button key={`g:${g.name}`}
                    onClick={() => go({ view: route.view, portfolio: null, group: g.name })}
                    aria-current={group === g.name ? 'page' : undefined}>
              {GroupIcon}{g.name}
            </button>
          ))}

          <div className="navlabel">Dataset</div>
          <button onClick={() => switchDataset('data')} aria-current={dataDir === 'data' ? 'page' : undefined}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <ellipse cx="12" cy="6" rx="8" ry="3" /><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6" />
            </svg>Live
          </button>
          <button onClick={() => switchDataset('data_demo')} aria-current={dataDir === 'data_demo' ? 'page' : undefined}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <rect x="3" y="4" width="18" height="16" rx="2" /><path d="M8 9h8M8 13h5" />
            </svg>Demo
          </button>
        </nav>

        {dataDir === 'data_demo' && (
          <div className="demoreset">
            {demoPhase === 'confirm' ? (
              <div role="group" aria-label="Confirm demo reset">
                <p>
                  Deletes everything in the demo dataset: its portfolios and anything you added
                  (portfolios, trades, groups), saved agent reports and summaries, and the
                  production job settings and run history. Then rebuilds the sample portfolios.
                  Sector betas are kept.
                </p>
                <div className="demoactions">
                  <button className="demobtn danger" onClick={runDemoReset}>Reset</button>
                  <button className="demobtn" onClick={() => setDemoPhase('idle')}>Cancel</button>
                </div>
              </div>
            ) : (
              <button className="demobtn" disabled={demoPhase === 'running'}
                      onClick={() => (demoEmpty ? runDemoReset() : setDemoPhase('confirm'))}>
                {demoPhase === 'running' ? 'Resetting…' : demoEmpty ? 'Set up demo data' : 'Reset demo data'}
              </button>
            )}
            {demoError && <p className="demoerror" role="alert">{demoError}</p>}
          </div>
        )}
      </aside>

      <main className="main">
        <div className="topbar">
          <h1>{TITLES[route.view]}</h1>
          {/* The scope is named in the header because every number below it
              changes meaning with it — a scoped screen must never be
              mistakeable for the whole portfolio. */}
          <span className="scopechip">{chip}</span>
          <div className="spacer" />
          <span className="sub num">{dataDir === 'data' ? 'Live dataset' : 'Demo dataset'}</span>
        </div>

        <Fragment key={resetTick}>
        {route.view === 'dashboard' ? (
          <Dashboard {...props} />
        ) : route.view === 'holdings' ? (
          <Holdings {...props} />
        ) : route.view === 'performance' ? (
          <Performance {...props} />
        ) : route.view === 'prices' ? (
          <Prices {...props} />
        ) : route.view === 'attribution' ? (
          <Attribution {...props} />
        ) : route.view === 'exposure' ? (
          <Exposure {...props} />
        ) : route.view === 'risk' ? (
          <Risk {...props} />
        ) : route.view === 'correlation' ? (
          <Correlation {...props} />
        ) : route.view === 'stress' ? (
          <Stress {...props} />
        ) : route.view === 'projection' ? (
          <Projection {...props} />
        ) : route.view === 'retirement' ? (
          <Retirement {...props} />
        ) : route.view === 'trades' ? (
          <Trades key={`${dataDir}|${route.portfolio ?? ''}`} {...props} />
        ) : route.view === 'positions' ? (
          <Positions key={`${dataDir}|${route.portfolio ?? ''}`} {...props}
                     onRailChange={() => setRailTick((t) => t + 1)} />
        ) : route.view === 'securities' ? (
          <SecurityMaster key={dataDir} dataDir={dataDir} />
        ) : route.view === 'funds' ? (
          <FundHoldings key={dataDir} dataDir={dataDir} />
        ) : route.view === 'portfolios' ? (
          <Portfolios key={dataDir} dataDir={dataDir} onChanged={portfoliosChanged} />
        ) : route.view === 'groups' ? (
          <Groups key={dataDir} dataDir={dataDir} onChanged={groupsChanged} />
        ) : (
          <Income {...props} />
        )}
        </Fragment>
      </main>
    </div>
  )
}
