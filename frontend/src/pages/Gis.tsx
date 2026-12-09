import { useEffect } from 'react'
import { useApi } from '../api'
import { useApp } from '../state'
import { Async, Btn, Card, DataTable, ErrorBox, Grid2, KV, LevelTag, Note, PageHeader, StatusTag, act } from '../components/ui'
import LogisticsMap from '../components/LogisticsMap'
import { InsightPanel, RouteComparison, WhyAtRisk } from '../components/Panels'
import RouteSelection, { type Compare } from '../components/RouteSelection'
import type { MapFocus } from '../components/LogisticsMap'
import { fx, riskColor } from '../format'
import type { InvItem, Insight, Loc, Route, Why } from '../types'

interface LocDetail { location: Loc; items: InvItem[]; why_at_risk: Why | null; insight: Insight | null; routes_to: Route[] }

export default function Gis() {
  const { route: appRoute, sel, sq, pick, go, refreshKey } = useApp()
  const locs = useApi<Loc[]>('/api/locations' + sq, refreshKey)
  const routes = useApi<Route[]>('/api/routes' + sq, refreshKey)
  const dest = sel.kind === 'loc' ? sel.id : routes.data?.find(r => r.id === sel.id)?.destination ?? null
  const detail = useApi<LocDetail>(sel.kind === 'loc' ? `/api/locations/${sel.id}` + sq : null, refreshKey)
  const cmp = useApi<Compare>(dest ? '/api/routes/compare' + (sq ? sq + '&' : '?') + 'destination=' + dest : null, refreshKey)
  const selRoute = cmp.data?.routes.find(r => r.id === cmp.data?.selected)
  const focus: MapFocus | undefined = cmp.data && selRoute
    ? { selected: cmp.data.selected, alternatives: cmp.data.routes.filter(r => r.id !== cmp.data?.selected).map(r => r.id), source: selRoute.depot, dest: cmp.data.destination }
    : undefined
  const activeRoute = sel.kind === 'rt' ? routes.data?.find(r => r.id === sel.id) : undefined

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && appRoute.route) {
        pick('loc', appRoute.loc ?? 'Base_04')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [appRoute.loc, appRoute.route, pick])

  if (locs.error && !locs.data) {
    return (
      <div>
        <PageHeader title="Map" subtitle="Route selection, corridor risk comparison, and forward base status." />
        <ErrorBox error={locs.error} onRetry={() => { locs.reload(); routes.reload() }} />
      </div>
    )
  }

  return (
    <div>
      <PageHeader
        title="Map"
        subtitle="Fictional corridor coordinates, weather/terrain exposure, and route feasibility comparison."
        action={sel.kind === 'rt' ? <Btn onClick={() => pick('loc', activeRoute?.destination ?? 'Base_04')}>Back to destination</Btn> : undefined}
      />

      <Grid2>
        <Card title="Scenario network map · routes and locations">
          {selRoute && cmp.data && (
            <div data-testid="route-banner" className="mb-2.5 border border-ac/70 bg-ins px-3.5 py-2 text-sm rounded flex flex-wrap items-center gap-2">
              <span className="text-act font-mono font-semibold tracking-wide">SELECTED {selRoute.id}</span>
              <span className="font-mono text-tx">{selRoute.depot} <span className="text-act">→</span> {selRoute.destination}</span>
              <span className="text-mu">·</span>
              <span className="tabular-nums">{fx(selRoute.distance_km)} km</span>
              <span className="text-mu">·</span>
              <span className="tabular-nums">ETA {selRoute.eta_h.toFixed(1)} h</span>
              <span className="text-mu">·</span>
              <span>risk <b className="text-tx">{selRoute.risk_level}</b> ({Math.round(selRoute.risk * 100)})</span>
              <span className="text-soft text-xs">
                {focus && focus.alternatives.length > 0 ? <>· alternatives (dashed): {focus.alternatives.join(', ')}</> : <>· single corridor</>}
              </span>
            </div>
          )}
          <Async state={locs} what="locations">
            {l => (
              <Async state={routes} what="routes">
                {r => (
                  <LogisticsMap
                    locs={l}
                    routes={r}
                    height={500}
                    focus={focus}
                    selectedLocId={dest}
                    onSelectLoc={id => pick('loc', id)}
                    onSelectRoute={id => pick('rt', id)}
                  />
                )}
              </Async>
            )}
          </Async>
          <Note>All depots, forward locations, coordinates, roads and terrain are fictional and simulated for this scenario.</Note>
        </Card>

        <div className="grid gap-3 content-start min-w-0">
          {sel.kind === 'loc' && (
            <Async state={detail} what="location detail">
              {d => {
                const l = d.location
                return (
                  <>
                    <Card
                      title={`${l.id} · Location status`}
                      action={<Btn onClick={() => go('fc', { loc: l.id })}>Forecast →</Btn>}
                    >
                      <div className="mb-2"><StatusTag s={l.status} /></div>
                      <KV
                        rows={[
                          ['Inventory status', `${l.n_critical} critical · ${l.n_warning} warning · ${l.n_normal} normal`],
                          ['Days remaining (min)', `${l.min_days?.toFixed(1)} d (${l.min_supply})`],
                          ['Predicted shortage', `${fx(l.short_units)} units / 14 d`],
                          ['Demand', `${fx(l.demand_per_day)} units / day`],
                          ['Risk level', l.status ?? '—'],
                        ]}
                      />
                      <DataTable compact label="Location supply status" head={['Supply', 'Days left', 'Status']}>
                        {d.items.slice(0, 5).map(i => (
                          <tr key={i.supply} className="row" {...act(() => go('fc', { loc: l.id, sup: i.supply }))}>
                            <td>{i.supply}</td>
                            <td className="font-mono tabular-nums">{i.days_left.toFixed(1)}</td>
                            <td><StatusTag s={i.status} /></td>
                          </tr>
                        ))}
                      </DataTable>
                    </Card>
                    {d.why_at_risk && <Card title="Why at risk"><WhyAtRisk why={d.why_at_risk} /></Card>}
                    <Card title="Location assessment (rule-based)" accent><InsightPanel i={d.insight} /></Card>
                  </>
                )
              }}
            </Async>
          )}

          {sel.kind === 'rt' && activeRoute && (
            <Card title={`${activeRoute.id} · Route risk`}>
              <div className="mb-2"><LevelTag level={activeRoute.risk_level} /></div>
              <KV
                rows={[
                  ['Corridor', `${activeRoute.depot} → ${activeRoute.destination}`],
                  ['Distance', `${fx(activeRoute.distance_km)} km`],
                  ['Est. travel time', `${activeRoute.eta_h.toFixed(1)} h (+${activeRoute.delay_h.toFixed(1)} h delay)`],
                  ['Terrain type', activeRoute.terrain.type],
                  ['Terrain difficulty', `${Math.round(activeRoute.terrain.difficulty * 100)} / 100`],
                  ['Elevation category', activeRoute.terrain.elevation_label],
                  ['Terrain risk score', `${Math.round(activeRoute.terrain.risk * 100)} / 100`],
                  ['Effective speed', `${activeRoute.effective_speed_kmh.toFixed(0)} km/h (nominal ${activeRoute.nominal_speed_kmh})`],
                  ['Road condition', activeRoute.road_label],
                  ['Weather risk', activeRoute.weather_level],
                  ['Vehicle capacity', `${fx(activeRoute.vehicle_capacity)} units at ${activeRoute.depot}`],
                  ['Route risk', <span style={{ color: riskColor(activeRoute.risk) }}>{Math.round(activeRoute.risk * 100)} / 100</span>],
                  ['PostGIS polyline length', activeRoute.geo_length_km ? `${activeRoute.geo_length_km} km (straight-line, on the spheroid)` : '—'],
                ]}
              />
              <Note>Route risk = 0.25 × road + 0.25 × weather + 0.30 × terrain + 0.20 × distance factor. Terrain also lowers speed, raising ETA.</Note>
            </Card>
          )}
          {sel.kind === 'rt' && !activeRoute && <Async state={routes}>{() => <Card>Unknown route.</Card>}</Async>}
        </div>
      </Grid2>

      <Async state={cmp} what="route selection">{c => <RouteSelection data={c} />}</Async>
      <div className="mb-3"><Async state={cmp} what="route comparison">{c => <RouteComparison data={c} />}</Async></div>

      <Card title="All corridors · Transport">
        <Async state={routes} what="routes">
          {rs => (
            <DataTable stickyFirstCol label="Corridor routes" head={['ID', 'From', 'To', 'km', 'ETA (h)', 'Road', 'Terrain · Risk', 'Weather', 'Capacity', 'Risk']}>
              {rs.map(r => (
                <tr key={r.id} className={`row ${sel.kind === 'rt' && sel.id === r.id ? 'sel' : ''}`} {...act(() => pick('rt', r.id, r.destination))}>
                  <td className="font-mono font-semibold">{r.id}</td>
                  <td className="font-mono">{r.depot}</td>
                  <td className="font-mono">{r.destination}</td>
                  <td className="font-mono tabular-nums">{fx(r.distance_km)}</td>
                  <td className="font-mono tabular-nums">{r.eta_h.toFixed(1)}</td>
                  <td>{r.road_label}</td>
                  <td>{r.terrain.type} · {Math.round(r.terrain.risk * 100)}</td>
                  <td>{r.weather_level}</td>
                  <td className="font-mono tabular-nums">{fx(r.vehicle_capacity)}</td>
                  <td><LevelTag level={r.risk_level} /></td>
                </tr>
              ))}
            </DataTable>
          )}
        </Async>
      </Card>
    </div>
  )
}
