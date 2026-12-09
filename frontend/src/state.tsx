import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { BASELINE, type DashboardSummary, type Scenario } from './types'
import { invalidateApiCache, qs, scenarioQs } from './api'
import { buildPath, parseRoute, sameScenario, VIEW_TITLE, type AppRoute, type Tab } from './router'

export type { AppRoute, Tab }
export interface Sel { kind: 'loc' | 'rt'; id: string }
export interface HeaderMeta {
  critical?: number
  modelId?: string
  modelFamily?: string
  fallbackReason?: string | null
  freshness?: DashboardSummary['freshness']
}

interface NavigateOpts { replace?: boolean; preserveScroll?: boolean }

interface Ctx {
  route: AppRoute
  tab: Tab | 'notfound'
  navigate: (next: Omit<AppRoute, 'pathname'> & { view: Tab }, opts?: NavigateOpts) => void
  go: (t: Tab, extra?: Partial<Omit<AppRoute, 'view' | 'pathname'>>) => void
  sel: Sel
  pick: (k: Sel['kind'], id: string, destLoc?: string) => void
  scenario: Scenario
  applyScenario: (s: Scenario) => void
  resetScenario: () => void
  scenarioActive: boolean
  sq: string
  refreshKey: number
  refresh: () => void
  headerMeta: HeaderMeta
  setHeaderMeta: (meta: HeaderMeta) => void
}

const C = createContext<Ctx>(null as unknown as Ctx)
export const useApp = () => useContext(C)

export function AppProvider({ children }: { children: ReactNode }) {
  const initialRoute = parseRoute(window.location.pathname, window.location.search)
  const [route, setRoute] = useState<AppRoute>(initialRoute)
  const [scenario, setScenario] = useState<Scenario>(initialRoute.scenario ?? BASELINE)
  const [refreshKey, setRefreshKey] = useState(0)
  const [headerMeta, setHeaderMeta] = useState<HeaderMeta>({})

  useEffect(() => {
    if (window.location.pathname === '/' || window.location.pathname === '') {
      window.history.replaceState(null, '', buildPath({ view: 'dash', scenario: initialRoute.scenario }))
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onPop = () => {
      const parsed = parseRoute(window.location.pathname, window.location.search)
      setRoute(parsed)
      if (parsed.scenario) setScenario(parsed.scenario)
      else if (parsed.view !== 'notfound') setScenario(BASELINE)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    document.title = `${VIEW_TITLE[route.view]} · Predictive Logistics Decision Support`
  }, [route.view])

  const scenarioActive = !sameScenario(scenario, BASELINE)

  const navigate = useCallback((next: Omit<AppRoute, 'pathname'> & { view: Tab }, opts?: NavigateOpts) => {
    const sc = next.scenario ?? scenario
    const url = buildPath({ ...next, scenario: sc })
    const parsed = parseRoute(url.split('?')[0], url.includes('?') ? '?' + url.split('?')[1] : '')
    if (url !== window.location.pathname + window.location.search) {
      if (opts?.replace) window.history.replaceState(null, '', url)
      else window.history.pushState(null, '', url)
    }
    setRoute(parsed)
    if (!opts?.preserveScroll) window.scrollTo(0, 0)
  }, [scenario])

  const go = useCallback((t: Tab, extra?: Partial<Omit<AppRoute, 'view' | 'pathname'>>) => {
    navigate({ view: t, ...extra })
  }, [navigate])

  const pick = useCallback((kind: Sel['kind'], id: string, destLoc?: string) => {
    if (kind === 'rt') {
      navigate({ view: 'gis', route: id, loc: destLoc })
    } else {
      navigate({ view: 'gis', loc: id })
    }
  }, [navigate])

  const sel: Sel = useMemo(() => {
    if (route.route) return { kind: 'rt', id: route.route }
    if (route.loc) return { kind: 'loc', id: route.loc }
    return { kind: 'loc', id: 'Base_04' }
  }, [route.loc, route.route])

  const applyScenario = useCallback((s: Scenario) => {
    setScenario(s)
    const url = buildPath({ view: 'dash', scenario: s })
    window.history.pushState(null, '', url)
    setRoute(parseRoute('/dashboard', url.includes('?') ? '?' + url.split('?')[1] : ''))
    window.scrollTo(0, 0)
  }, [])

  const resetScenario = useCallback(() => {
    setScenario(BASELINE)
    if (route.view !== 'notfound') {
      // Resetting also drops a Simulation preview, so the sliders return to baseline instead of the last run.
      const url = buildPath({ ...route, view: route.view, preview: undefined, scenario: BASELINE })
      window.history.replaceState(null, '', url)
      setRoute(parseRoute(url.split('?')[0], url.includes('?') ? '?' + url.split('?')[1] : ''))
    }
  }, [route])

  const refresh = useCallback(() => {
    invalidateApiCache()
    setRefreshKey(k => k + 1)
  }, [])

  const value = useMemo<Ctx>(() => ({
    route,
    tab: route.view,
    navigate,
    go,
    sel,
    pick,
    scenario,
    applyScenario,
    resetScenario,
    scenarioActive,
    sq: scenarioActive ? qs(scenarioQs(scenario)) : '',
    refreshKey,
    refresh,
    headerMeta,
    setHeaderMeta,
  }), [route, navigate, go, sel, pick, scenario, applyScenario, resetScenario, scenarioActive, refreshKey, refresh, headerMeta])

  return <C.Provider value={value}>{children}</C.Provider>
}
