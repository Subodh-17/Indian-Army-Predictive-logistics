import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ApiError, get } from './api'
import { AuthProvider, useAuth, type Role } from './auth'
import { AppProvider, useApp, type Tab } from './state'
import { ThemeProvider, useTheme } from './theme'
import type { Health } from './types'
import { Btn, Loading, ToastProvider } from './components/ui'
import { FreshnessStamp } from './components/FreshnessStamp'
import { describeBuild } from './apiBase'
import { roadLabel, weatherLabel } from './format'
import { createPoller, healthSignature } from './polling'
import Login from './pages/Login'
import NotFound from './pages/NotFound'

const Dashboard = lazy(() => import('./pages/Dashboard'))
const Forecast = lazy(() => import('./pages/Forecast'))
const Gis = lazy(() => import('./pages/Gis'))
const Inventory = lazy(() => import('./pages/Inventory'))
const Simulation = lazy(() => import('./pages/Simulation'))
const Models = lazy(() => import('./pages/Models'))
const System = lazy(() => import('./pages/System'))
const Users = lazy(() => import('./pages/Users'))

const PRIMARY_NAV: [Tab, string, Role][] = [
  ['dash', 'Dashboard', 'viewer'],
  ['gis', 'Map', 'viewer'],
  ['fc', 'Forecast', 'viewer'],
  ['inv', 'Inventory', 'viewer'],
  ['sim', 'Simulation', 'viewer'],
  ['mdl', 'Models', 'viewer'],
]

const UTILITY_NAV: [Tab, string, Role][] = [
  ['sys', 'System', 'viewer'],
  ['usr', 'Users', 'admin'],
]

const ICONS: Record<Tab, React.ReactNode> = {
  dash: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2zM14 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z" /></svg>,
  gis: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7" /></svg>,
  fc: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M7 12l3-3 3 3 4-4M8 21l4-4 4 4M3 4h18M4 4h16v12a1 1 0 01-1 1H5a1 1 0 01-1-1V4z" /></svg>,
  inv: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4" /></svg>,
  sim: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6V4m0 2a2 2 0 100 4m0-4a2 2 0 110 4m-6 8a2 2 0 100-4m0 4a2 2 0 110-4m0 4v2m0-6V4m6 6v10m6-2a2 2 0 100-4m0 4a2 2 0 110-4m0 4v2m0-6V4" /></svg>,
  mdl: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 3v2m6-2v2M9 19v2m6-2v2M5 9H3m2 6H3m18-6h-2m2 6h-2M7 19h10a2 2 0 002-2V7a2 2 0 00-2-2H7a2 2 0 00-2 2v10a2 2 0 002 2zM9 9h6v6H9V9z" /></svg>,
  sys: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 12h14M5 12a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v4a2 2 0 01-2 2M5 12a2 2 0 00-2 2v4a2 2 0 002 2h14a2 2 0 002-2v-4a2 2 0 00-2-2m-2-4h.01M17 16h.01" /></svg>,
  usr: <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4.354a4 4 0 110 5.292M15 21H3v-1a6 6 0 0112 0v1zm0 0h6v-1a6 6 0 00-9-5.197M13 7a4 4 0 11-8 0 4 4 0 018 0z" /></svg>,
}

function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const { theme, toggle } = useTheme()
  const light = theme === 'light'
  return (
    <button
      type="button"
      role="switch"
      aria-checked={light}
      data-testid="theme-toggle"
      onClick={toggle}
      aria-label={light ? 'Light theme active. Switch to dark theme' : 'Dark theme active. Switch to light theme'}
      title={light ? 'Switch to dark theme' : 'Switch to light theme'}
      className={`flex items-center ${compact ? 'justify-center px-1' : 'justify-between px-2.5'} min-h-[36px] max-md:min-h-[44px] border border-ln bg-pn2 text-tx py-1.5 rounded cursor-pointer text-xs hover:border-mu w-full transition-colors`}
    >
      <span className={`font-mono tracking-wider font-semibold ${compact ? 'sr-only' : 'text-xs'}`}>
        {light ? 'LIGHT THEME' : 'DARK THEME'}
      </span>
      <span aria-hidden className="inline-block w-7 h-3.5 border border-mu/70 rounded-full relative bg-pn shrink-0">
        <i className={`absolute top-px w-2.5 h-2.5 rounded-full bg-act transition-all duration-150 ${light ? 'left-[14px]' : 'left-px'}`} />
      </span>
    </button>
  )
}

function Shell() {
  const { tab, go, scenario, scenarioActive, resetScenario, headerMeta } = useApp()
  const { user, logout, can } = useAuth()
  const [loginOpen, setLoginOpen] = useState(false)
  const [outErr, setOutErr] = useState<string | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [hErr, setHErr] = useState<ApiError | null>(null)
  const [moreOpen, setMoreOpen] = useState(false)
  const moreSheetRef = useRef<HTMLDivElement>(null)
  const moreOpenerRef = useRef<Element | null>(null)
  useEffect(() => {
    if (moreOpen) {
      moreOpenerRef.current = document.activeElement
      const id = window.setTimeout(() => {
        moreSheetRef.current?.querySelector<HTMLElement>('button')?.focus()
      }, 0)
      return () => window.clearTimeout(id)
    } else if (moreOpenerRef.current instanceof HTMLElement && moreOpenerRef.current.isConnected) {
      moreOpenerRef.current.focus()
      moreOpenerRef.current = null
    }
  }, [moreOpen])
  const [railCollapsed, setRailCollapsed] = useState(() => {
    try { return localStorage.getItem('rail-collapsed') === '1' } catch { return false }
  })
  const pendingG = useRef<number>(0)

  useEffect(() => { if (user) setLoginOpen(false) }, [user])

  useEffect(() => {
    let alive = true
    const poller = createPoller(
      () =>
        get<Health>('/api/health')
          .then(h => { if (alive) { setHealth(h); setHErr(null) } return healthSignature(h) })
          .catch(e => { if (alive) { setHErr(e); setHealth(null) } return null }),
      {
        isHidden: () => document.visibilityState === 'hidden',
        setTimer: (fn, ms) => window.setTimeout(fn, ms),
        clearTimer: id => window.clearTimeout(id as number),
      },
    )
    const onVis = () => poller.visibilityChanged()
    document.addEventListener('visibilitychange', onVis)
    poller.start()
    return () => { alive = false; poller.stop(); document.removeEventListener('visibilitychange', onVis) }
  }, [])

  // Keyboard shortcuts: / (search focus), g + d/m/f/i/s (quick navigation), Esc (close overlays)
  useEffect(() => {
    const isEditable = (t: EventTarget | null) => {
      if (!(t instanceof HTMLElement)) return false
      const tag = t.tagName.toLowerCase()
      return tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && moreOpen) {
        setMoreOpen(false)
        return
      }
      if (e.ctrlKey || e.metaKey || e.altKey || isEditable(e.target)) return
      if (e.key === '/') {
        const searchEl = document.querySelector<HTMLInputElement>('[data-search-input="true"]')
        if (searchEl) {
          e.preventDefault()
          searchEl.focus()
        }
        return
      }
      if (e.key === 'g') {
        pendingG.current = Date.now()
        return
      }
      if (Date.now() - pendingG.current < 1000) {
        const map: Record<string, Tab> = { d: 'dash', m: 'gis', f: 'fc', i: 'inv', s: 'sim' }
        const target = map[e.key.toLowerCase()]
        if (target) {
          e.preventDefault()
          pendingG.current = 0
          go(target)
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [go, moreOpen])

  function toggleRail() {
    setRailCollapsed(prev => {
      const next = !prev
      try { localStorage.setItem('rail-collapsed', next ? '1' : '0') } catch { /* ignore */ }
      return next
    })
  }

  const down = hErr !== null || (health !== null && health.status !== 'ok')
  const build = describeBuild(import.meta.env.VITE_GIT_SHA, health?.build?.git_sha)
  const fcStatus = health?.components?.forecast_model?.status
  const modelFamily = headerMeta.modelFamily ?? health?.components?.forecast_model?.family
  const critCount = headerMeta.critical ?? null

  const page =
    tab === 'notfound' ? <NotFound />
      : tab === 'dash' ? <Dashboard />
        : tab === 'gis' ? <Gis />
          : tab === 'fc' ? <Forecast />
            : tab === 'inv' ? <Inventory />
              : tab === 'sim' ? <Simulation />
                : tab === 'mdl' ? <Models />
                  : tab === 'sys' ? <System />
                    : tab === 'usr' ? (can('admin') ? <Users /> : <div role="alert" className="border border-wr bg-warnbg p-4 rounded text-wr">User administration requires the admin role.</div>)
                      : <NotFound />

  const desktopGridClass = railCollapsed
    ? 'md:grid-cols-[56px_1fr]'
    : 'md:grid-cols-[56px_1fr] xl:grid-cols-[220px_1fr]'

  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-[2000] focus:bg-pn focus:text-tx focus:px-3 focus:py-2 focus:border focus:border-ac">
        Skip to main content
      </a>

      <div className={`grid min-h-screen grid-cols-1 ${desktopGridClass}`}>
        {/* Left Navigation Rail (Tablet 56px compact, Desktop 220px collapsible) */}
        <aside className="hidden md:flex flex-col justify-between bg-side border-r border-ln py-3 px-2 select-none">
          <div className="space-y-3">
            <div className={`flex items-center ${railCollapsed ? 'justify-center' : 'justify-between'} px-1 pb-2.5 border-b border-ln`}>
              <div className={railCollapsed ? 'sr-only' : 'hidden xl:block'}>
                <div className="text-xs tracking-[.12em] text-act font-bold font-mono uppercase leading-tight">
                  Predictive Logistics
                </div>
                <div className="font-mono text-xs text-mu">Decision Support</div>
              </div>
              <span aria-hidden className={railCollapsed ? 'font-mono text-xs font-bold text-act' : 'xl:hidden font-mono text-xs font-bold text-act'}>PL</span>
            </div>

            <nav aria-label="Primary navigation" className="space-y-1">
              {PRIMARY_NAV.filter(n => can(n[2])).map(([k, label]) => {
                const active = tab === k
                return (
                  <button
                    key={k}
                    type="button"
                    onClick={() => go(k)}
                    aria-label={label}
                    aria-current={active ? 'page' : undefined}
                    title={label}
                    className={`flex items-center gap-2.5 w-full ${railCollapsed ? 'justify-center px-0' : 'justify-center xl:justify-start px-2.5'} py-2 border-l-2 rounded-r cursor-pointer text-sm transition-colors ${
                      active ? 'border-ac bg-hov text-hi font-semibold' : 'border-transparent text-tx/80 hover:bg-pn2 hover:text-tx'
                    }`}
                  >
                    <span className={active ? 'text-act' : 'text-mu'}>{ICONS[k]}</span>
                    <span className={railCollapsed ? 'sr-only' : 'sr-only xl:not-sr-only xl:truncate'}>{label}</span>
                  </button>
                )
              })}

              <div className="my-2 border-t border-ln" />

              {UTILITY_NAV.filter(n => can(n[2])).map(([k, label]) => {
                const active = tab === k
                return (
                  <button
                    key={k}
                    type="button"
                    onClick={() => go(k)}
                    aria-label={label}
                    aria-current={active ? 'page' : undefined}
                    title={label}
                    className={`flex items-center gap-2.5 w-full ${railCollapsed ? 'justify-center px-0' : 'justify-center xl:justify-start px-2.5'} py-2 border-l-2 rounded-r cursor-pointer text-sm transition-colors ${
                      active ? 'border-ac bg-hov text-hi font-semibold' : 'border-transparent text-tx/80 hover:bg-pn2 hover:text-tx'
                    }`}
                  >
                    <span className={active ? 'text-act' : 'text-mu'}>{ICONS[k]}</span>
                    <span className={railCollapsed ? 'sr-only' : 'sr-only xl:not-sr-only xl:truncate'}>{label}</span>
                  </button>
                )
              })}
            </nav>
          </div>

          <div className="space-y-2.5 pt-2 border-t border-ln">
            <button
              type="button"
              onClick={toggleRail}
              aria-label={railCollapsed ? 'Expand navigation sidebar' : 'Collapse navigation sidebar'}
              title={railCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              className="hidden xl:flex items-center justify-center gap-2 w-full py-1.5 rounded border border-ln bg-pn2 text-mu hover:text-tx cursor-pointer font-mono text-xs"
            >
              <span>{railCollapsed ? '»' : '« Collapse'}</span>
            </button>
            <ThemeToggle compact={railCollapsed} />
            {user ? (
              <div className="panel p-2 text-xs" data-testid="user-box">
                <div className={railCollapsed ? 'sr-only' : 'hidden xl:block'}>
                  <div className="text-mu font-mono uppercase">Signed in</div>
                  <div className="text-tx font-semibold break-all mt-0.5" data-testid="user-name">{user.username}</div>
                  <div className="text-mu font-mono uppercase mb-2" data-testid="user-role">{user.role}</div>
                </div>
                <Btn
                  className="w-full justify-center"
                  title="Sign out"
                  aria-label="Sign out"
                  onClick={() => { setOutErr(null); logout().catch(() => setOutErr('Sign-out failed. Try again.')) }}
                >
                  <span className={railCollapsed ? 'sr-only' : 'sr-only xl:not-sr-only xl:inline'}>SIGN OUT</span>
                  <span className={railCollapsed ? 'inline font-mono' : 'xl:hidden font-mono'}>⏻</span>
                </Btn>
                {outErr && <div role="alert" className="text-cr mt-1 text-xs">{outErr}</div>}
              </div>
            ) : (
              <div className="panel p-2 text-xs" data-testid="evaluator-box">
                <div className={railCollapsed ? 'sr-only' : 'hidden xl:block mb-2'}>
                  <div className="text-mu font-mono uppercase">Evaluator mode</div>
                  <div className="text-tx font-semibold" data-testid="evaluator-indicator">Read only</div>
                </div>
                <Btn primary onClick={() => setLoginOpen(true)} className="w-full justify-center" data-testid="sign-in-btn" title="Sign in">
                  <span className={railCollapsed ? 'sr-only' : 'sr-only xl:not-sr-only xl:inline'}>SIGN IN</span>
                  <span className={railCollapsed ? 'inline font-mono' : 'xl:hidden font-mono'}>→</span>
                </Btn>
              </div>
            )}
          </div>
        </aside>

        {/* Main Viewport */}
        <main id="main" tabIndex={-1} className="min-w-0 flex flex-col outline-none">
          {/* Condensed Sticky Status Bar (< 56px tall so content starts <= 120px from top) */}
          <header className="flex items-center justify-between gap-2 px-3 md:px-4 min-h-[40px] py-1.5 border-b border-ln bg-side font-mono text-xs text-mu sticky top-0 z-[1000]">
            <div className="flex items-center gap-3 min-w-0">
              <span className="flex items-center gap-1.5 whitespace-nowrap">
                <span className={`inline-block w-2 h-2 rounded-full ${down ? 'bg-cr' : 'bg-ok'}`} />
                <b className="text-tx">
                  {hErr?.code === 'BACKEND_UNREACHABLE' ? 'UNREACHABLE' : hErr?.code === 'NOT_READY' ? 'STARTING' : down ? 'DB OFFLINE' : fcStatus === 'fallback_to_statistical' ? 'FALLBACK' : health ? 'NOMINAL' : 'CONNECTING'}
                </b>
              </span>
              <span className="hidden sm:inline whitespace-nowrap">
                DB <b className="text-tx" data-testid="db-status">{health?.database.connected ? 'POSTGIS ' + (health.database.postgis?.split(' ')[0] ?? '') : hErr || health ? 'DOWN' : '…'}</b>
              </span>
              <span className="hidden md:inline whitespace-nowrap" title="Forecast model driving inventory and alerts">
                MODEL <b className="text-tx" data-testid="active-model">{modelFamily ? (modelFamily === 'machine_learning' ? 'TRAINED ML' : 'STATISTICAL') : '…'}</b>
              </span>
              <span className="hidden lg:inline">
                {headerMeta.freshness && (
                  <FreshnessStamp
                    historyThrough={headerMeta.freshness.history_through}
                    forecastsGeneratedAt={headerMeta.freshness.forecasts_generated_at}
                    compact
                  />
                )}
              </span>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {critCount !== null && critCount > 0 && (
                <button
                  type="button"
                  onClick={() => go('dash')}
                  data-testid="critical-chip"
                  className="cursor-pointer border border-cr/60 text-cr min-h-[32px] px-2.5 py-0.5 rounded bg-cr/10 hover:bg-cr/20 font-mono text-xs font-semibold flex items-center gap-1"
                >
                  ▲ {critCount} CRITICAL
                </button>
              )}
              {!user && (
                <button
                  type="button"
                  onClick={() => setLoginOpen(true)}
                  className="md:hidden min-h-[32px] px-2.5 border border-ac rounded bg-ac text-onac font-mono text-xs font-semibold cursor-pointer"
                >
                  Sign in
                </button>
              )}
            </div>
          </header>

          {down && (
            <div role="alert" className="bg-errbg border-b border-cr text-errtx px-4 py-1.5 text-sm">
              {hErr?.code === 'BACKEND_UNREACHABLE'
                ? 'The service is unreachable. Data on screen may be out of date.'
                : hErr?.code === 'NOT_READY'
                  ? 'The service is starting up (database migrations and forecasts).'
                  : 'The database is not responding. Data on screen may be out of date.'}
            </div>
          )}

          {fcStatus === 'fallback_to_statistical' && (
            <div role="alert" className="bg-warnbg border-b border-wr text-wr px-4 py-1.5 text-sm" data-testid="fallback-banner">
              Trained forecasting model unavailable; statistical fallback is active. See System for details.
            </div>
          )}

          {scenarioActive && (
            <div className="bg-warnbg border-b border-wr text-wr px-4 py-1.5 text-sm flex gap-3 items-center flex-wrap" data-testid="scenario-banner">
              SCENARIO ACTIVE — demand +{Math.round(scenario.demand * 100)}% · weather {weatherLabel(scenario.weather)} · road {roadLabel(scenario.road)} · fleet {Math.round(scenario.vehicles * 100)}%
              <Btn onClick={resetScenario}>Clear</Btn>
            </div>
          )}

          <div className="px-3 md:px-5 pt-3 pb-20 md:pb-8 flex-1">
            <Suspense fallback={<Loading what="view" />}>
              {page}
            </Suspense>
          </div>

          <footer className="hidden md:flex bg-footbg border-t border-ac/50 text-act px-4 py-1.5 text-xs items-center justify-between flex-wrap gap-2">
            <div>
              <b>Decision Support Only</b> — Illustrative scenario with fictional coordinates and simulated telemetry. Final decisions remain with authorised personnel.
            </div>
            <div className="font-mono text-xs text-mu" data-testid="build-stamp" title="Commit the web app and API were built from">
              web {build.web ?? 'dev'} · api {build.api ?? (health ? 'unknown' : '…')}
              {build.skew && <span className="text-wr ml-2" data-testid="build-skew">· versions differ</span>}
            </div>
          </footer>
        </main>
      </div>

      {/* Mobile Fixed Bottom Navigation Bar (< 768px) */}
      <nav aria-label="Mobile navigation" className="md:hidden fixed bottom-0 inset-x-0 z-[1200] bg-side border-t border-ln grid grid-cols-4">
        {([['dash', 'Dashboard'], ['gis', 'Map'], ['inv', 'Inventory']] as [Tab, string][]).map(([k, label]) => {
          const active = tab === k
          return (
            <button
              key={k}
              type="button"
              onClick={() => { setMoreOpen(false); go(k) }}
              aria-current={active ? 'page' : undefined}
              className={`min-h-[48px] flex flex-col items-center justify-center gap-0.5 text-xs cursor-pointer ${
                active ? 'text-act font-semibold bg-hov/50' : 'text-mu'
              }`}
            >
              {ICONS[k]}
              <span>{label}</span>
            </button>
          )
        })}
        <button
          type="button"
          onClick={() => setMoreOpen(v => !v)}
          aria-expanded={moreOpen}
          className={`min-h-[48px] flex flex-col items-center justify-center gap-0.5 text-xs cursor-pointer ${
            moreOpen || ['fc', 'sim', 'mdl', 'sys', 'usr'].includes(tab) ? 'text-act font-semibold bg-hov/50' : 'text-mu'
          }`}
        >
          <span className="font-mono text-base leading-none">•••</span>
          <span>More</span>
        </button>
      </nav>

      {/* Mobile More Sheet */}
      {moreOpen && (
        <div className="md:hidden fixed inset-0 z-[1190] bg-black/50 flex items-end pb-[49px]" onClick={() => setMoreOpen(false)}>
          <div
            ref={moreSheetRef}
            role="dialog"
            aria-modal="true"
            aria-label="More navigation and settings"
            className="w-full bg-pn border-t border-ln p-3 space-y-2"
            onClick={e => e.stopPropagation()}
          >
            <div className="grid grid-cols-2 gap-2">
              {([['fc', 'Forecast'], ['sim', 'Simulation'], ['mdl', 'Models'], ['sys', 'System'], ...(can('admin') ? [['usr', 'Users'] as [Tab, string]] : [])] as [Tab, string][]).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => { setMoreOpen(false); go(k) }}
                  className={`min-h-[44px] flex items-center gap-2 px-3 rounded border text-sm cursor-pointer ${
                    tab === k ? 'border-ac bg-hov text-hi font-semibold' : 'border-ln bg-pn2 text-tx'
                  }`}
                >
                  {ICONS[k]}
                  <span>{label}</span>
                </button>
              ))}
            </div>
            <ThemeToggle />
            <div className="flex items-center justify-between gap-2 pt-1 border-t border-ln text-xs font-mono text-mu">
              <span>{user ? `${user.username} (${user.role})` : 'Evaluator (Read-only)'}</span>
              {user ? (
                <Btn onClick={() => { setMoreOpen(false); void logout() }}>Sign out</Btn>
              ) : (
                <Btn primary onClick={() => { setMoreOpen(false); setLoginOpen(true) }}>Sign in</Btn>
              )}
            </div>
          </div>
        </div>
      )}

      {loginOpen && <Login onClose={() => setLoginOpen(false)} onSuccess={() => setLoginOpen(false)} />}
    </>
  )
}

function Gate() {
  return <AppProvider><Shell /></AppProvider>
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <Gate />
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  )
}
