import { BASELINE, type Scenario, type Status } from './types'

export type RouteView = 'dash' | 'gis' | 'fc' | 'inv' | 'sim' | 'mdl' | 'sys' | 'usr' | 'notfound'

export type Tab = Exclude<RouteView, 'notfound'>

export interface AppRoute {
  view: RouteView
  pathname: string
  loc?: string
  route?: string
  sup?: string
  h?: 7 | 14 | 30
  status?: Status
  /** Applied scenario: drives every screen. Only `?scenario=` sets it. */
  scenario?: Scenario
  /** Simulation-only slider values of the last preview run (`?preview=`). Never applied to other screens. */
  preview?: Scenario
}

const VALID_ID = /^[A-Za-z0-9_.-]{1,40}$/
const cleanId = (v: string | null): string | undefined => {
  const t = (v ?? '').trim()
  return t && VALID_ID.test(t) ? t : undefined
}

const clamp = (n: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, n))

export function sameScenario(a: Scenario, b: Scenario): boolean {
  return (
    Math.abs(a.demand - b.demand) < 1e-6 &&
    Math.abs(a.weather - b.weather) < 1e-6 &&
    Math.abs(a.road - b.road) < 1e-6 &&
    Math.abs(a.vehicles - b.vehicles) < 1e-6 &&
    (a.delay_days ?? 0) === (b.delay_days ?? 0) &&
    idList(a.closed_routes) === idList(b.closed_routes) &&
    idList(a.closed_depots) === idList(b.closed_depots)
  )
}

const idList = (ids?: string[]) => [...new Set(ids ?? [])].sort().join(',')
/** Closed routes, depots out of use and supply delay: scenario parts that an API release before this one does not know. */
export const hasDisruption = (s: Scenario) => Boolean(s.closed_routes?.length || s.closed_depots?.length || s.delay_days)

export function encodeScenarioParam(s: Scenario): string | undefined {
  const r = (n: number) => Number(n.toFixed(2))
  const delay = r(clamp(s.delay_days ?? 0, 0, 7))
  if (sameScenario({ ...s, delay_days: delay > 0 ? delay : undefined }, BASELINE)) return undefined
  return (
    `d${r(clamp(s.demand, 0, 0.5))}-w${r(clamp(s.weather, 0, 1))}-r${r(clamp(s.road, 0, 1))}-v${r(clamp(s.vehicles, 0.5, 1))}` +
    (delay > 0 ? `~t${delay}` : '') +
    (s.closed_routes?.length ? `~x${idList(s.closed_routes)}` : '') +
    (s.closed_depots?.length ? `~y${idList(s.closed_depots)}` : '')
  )
}

export function decodeScenarioParam(raw: string | null): Scenario | undefined {
  if (!raw) return undefined
  const m =
    /^d([0-9.]+)-w([0-9.]+)-r([0-9.]+)-v([0-9.]+)(?:~t([0-6](?:\.\d{1,2})?|7(?:\.0{1,2})?))?(?:~x([A-Za-z0-9_.,-]{1,400}))?(?:~y([A-Za-z0-9_.,-]{1,200}))?$/.exec(
      raw.trim()
    )
  if (!m) return undefined
  const d = Number(m[1]),
    w = Number(m[2]),
    r = Number(m[3]),
    v = Number(m[4])
  if (![d, w, r, v].every(Number.isFinite)) return undefined
  const closedRoutes = m[6] ? [...new Set(m[6].split(',').filter(Boolean))] : []
  const closedDepots = m[7] ? [...new Set(m[7].split(',').filter(Boolean))] : []
  return {
    demand: clamp(d, 0, 0.5),
    weather: clamp(w, 0, 1),
    road: clamp(r, 0, 1),
    vehicles: clamp(v, 0.5, 1),
    ...(m[5] && Number(m[5]) > 0 && { delay_days: Number(m[5]) }),
    ...(closedRoutes.length > 0 && { closed_routes: closedRoutes }),
    ...(closedDepots.length > 0 && { closed_depots: closedDepots }),
  }
}

export const VIEW_PATH: Record<Tab, string> = {
  dash: '/dashboard',
  gis: '/map',
  fc: '/forecast',
  inv: '/inventory',
  sim: '/simulation',
  mdl: '/models',
  sys: '/system',
  usr: '/admin/users',
}

export const VIEW_TITLE: Record<RouteView, string> = {
  dash: 'Dashboard',
  gis: 'Map',
  fc: 'Forecast',
  inv: 'Inventory',
  sim: 'Simulation',
  mdl: 'Models',
  sys: 'System',
  usr: 'Users',
  notfound: 'Not Found',
}

/** Parse URL pathname + query string into a validated route object. */
export function parseRoute(pathname: string, search = ''): AppRoute {
  const norm = '/' + pathname.replace(/^\/+|\/+$/g, '').toLowerCase() || '/'
  const sp = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search)
  const scenario = decodeScenarioParam(sp.get('scenario'))

  if (norm === '/' || norm === '/dashboard') {
    return { view: 'dash', pathname: '/dashboard', loc: cleanId(sp.get('loc')), route: cleanId(sp.get('route')), scenario }
  }
  if (norm === '/map') {
    return { view: 'gis', pathname: '/map', loc: cleanId(sp.get('loc')), route: cleanId(sp.get('route')), scenario }
  }
  if (norm === '/forecast') {
    const hRaw = Number(sp.get('h'))
    const h: 7 | 14 | 30 = hRaw === 7 || hRaw === 30 ? hRaw : 14
    return { view: 'fc', pathname: '/forecast', loc: cleanId(sp.get('loc')), sup: cleanId(sp.get('sup')), h, scenario }
  }
  if (norm === '/inventory') {
    const stRaw = (sp.get('status') ?? '').toUpperCase()
    const status: Status | undefined = stRaw === 'CRITICAL' || stRaw === 'WARNING' || stRaw === 'NORMAL' ? stRaw : undefined
    return { view: 'inv', pathname: '/inventory', loc: cleanId(sp.get('loc')), sup: cleanId(sp.get('sup')), status, scenario }
  }
  if (norm === '/simulation') {
    return { view: 'sim', pathname: '/simulation', preview: decodeScenarioParam(sp.get('preview')), scenario }
  }
  if (norm === '/models') {
    return { view: 'mdl', pathname: '/models', scenario }
  }
  if (norm === '/system') {
    return { view: 'sys', pathname: '/system', scenario }
  }
  if (norm === '/admin/users') {
    return { view: 'usr', pathname: '/admin/users', scenario }
  }
  return { view: 'notfound', pathname: pathname || '/' }
}

/** Serialize an AppRoute back into a clean canonical URL (preserving scenario when active). */
export function buildPath(route: Omit<AppRoute, 'pathname'> & { view: Tab }, activeScenario?: Scenario): string {
  const base = VIEW_PATH[route.view]
  const sp = new URLSearchParams()
  if (route.view === 'gis' || route.view === 'dash') {
    if (route.loc) sp.set('loc', route.loc)
    if (route.route) sp.set('route', route.route)
  } else if (route.view === 'fc') {
    if (route.loc) sp.set('loc', route.loc)
    if (route.sup) sp.set('sup', route.sup)
    if (route.h && route.h !== 14) sp.set('h', String(route.h))
  } else if (route.view === 'inv') {
    if (route.loc) sp.set('loc', route.loc)
    if (route.sup) sp.set('sup', route.sup)
    if (route.status) sp.set('status', route.status)
  } else if (route.view === 'sim') {
    const pv = route.preview ? encodeScenarioParam(route.preview) : undefined
    if (pv) sp.set('preview', pv)
  }
  const sc = route.scenario ?? activeScenario
  const scParam = sc ? encodeScenarioParam(sc) : undefined
  if (scParam) sp.set('scenario', scParam)
  const q = sp.toString()
  return q ? `${base}?${q}` : base
}
