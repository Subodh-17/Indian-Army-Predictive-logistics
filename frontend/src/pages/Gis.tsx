import { useEffect } from 'react'
import { useApi } from '../api'
import { useApp } from '../state'
import { Async, Btn, Card, DataTable, ErrorBox, KV, LevelTag, Note, PageHeader, StatusTag, Tag, act } from '../components/ui'
import LogisticsMap from '../components/LogisticsMap'
import { InsightPanel, WhyAtRisk } from '../components/Panels'
import RouteSelection, { type Compare } from '../components/RouteSelection'
import type { MapFocus } from '../components/LogisticsMap'
import { blockedText, formatCover, fx, NO_STOCKOUT, riskColor, statusGlyph } from '../format'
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
    ? { selected: cmp.data.selected, alternatives: cmp.data.routes.filter(r => r.feasible && r.id !== cmp.data?.selected).map(r => r.id), source: selRoute.depot, dest: cmp.data.destination }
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
        <PageHeader title="Map" subtitle="Which route reaches each base, how risky it is, and what the alternatives cost." />
        <ErrorBox error={locs.error} onRetry={() => { locs.reload(); routes.reload() }} />
      </div>
    )
  }

  return (
    <div>
      <PageHeader
        title="Map"
        subtitle="Which route reaches each base, how risky it is, and what the alternatives cost."
        action={sel.kind === 'rt' ? <Btn onClick={() => pick('loc', activeRoute?.destination ?? 'Base_04')}>Back to destination</Btn> : undefined}
      />

      <div className="flex flex-wrap gap-2 mb-4" role="group" aria-label="Destination base" data-testid="destination-picker">
        {(locs.data ?? []).filter(l => l.kind === 'FORWARD').map(l => (
          <Btn key={l.id} active={dest === l.id} aria-pressed={dest === l.id} onClick={() => pick('loc', l.id)} className="max-md:min-h-[44px]" title={l.status ?? undefined}>
            <span aria-hidden className={`w-2 h-2 rounded-full ${l.status === 'CRITICAL' ? 'bg-cr' : l.status === 'WARNING' ? 'bg-wrf' : 'bg-ok'}`} />
            {l.id} <span className="text-xs">{statusGlyph(l.status)}</span><span className="sr-only">{l.status?.toLowerCase()}</span>
          </Btn>
        ))}
      </div>

      <div className="grid gap-4 mb-4 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] items-start">
        <Card title="Network map" meta="All places, roads and terrain are fictional">
          {selRoute && cmp.data && (
            <div data-testid="route-banner" className="mb-2.5 text-sm text-soft tabular-nums">
              <b className="text-tx">{selRoute.id}</b> {selRoute.depot} to {selRoute.destination}: {fx(selRoute.distance_km)} km, {selRoute.eta_h.toFixed(1)} h, {selRoute.risk_level.toLowerCase()} risk{focus && focus.alternatives.length > 0 ? ` · dashed: ${focus.alternatives.join(', ')}` : ' · only open corridor'}{cmp.data.routes.filter(r => !r.feasible).map(r => ` · ${r.id} ${blockedText(r)}`).join('')}
            </div>
          )}
          <Async state={locs} what="locations">
            {l => (
              <Async state={routes} what="routes">
                {r => (
                  <LogisticsMap
                    locs={l}
                    routes={r}
                    height={window.innerWidth < 768 ? 340 : 500}
                    focus={focus}
                    selectedLocId={dest}
                    onSelectLoc={id => pick('loc', id)}
                    onSelectRoute={id => pick('rt', id)}
                  />
                )}
              </Async>
            )}
          </Async>
        </Card>

        <div className="grid gap-4 content-start min-w-0">
          <Async state={cmp} what="route selection">{c => <RouteSelection data={c} onPick={r => pick('rt', r.id, r.destination)} />}</Async>
        </div>
      </div>

        <div className="grid gap-4 mb-4 lg:grid-cols-2 items-start min-w-0">
        {sel.kind === 'loc' && (
          <Async state={detail} what="location detail">
            {d => {
              const l = d.location
              return (
                <>
                  <Card
                    title={`${l.id} status`}
                    action={<Btn onClick={() => go('fc', { loc: l.id, sup: l.min_supply ?? undefined })}>Open forecast</Btn>}
                  >
                    <div className="mb-2"><StatusTag s={l.status} /></div>
                    <KV
                      rows={[
                        ['Positions', `${l.n_critical} critical · ${l.n_warning} warning · ${l.n_normal} normal`],
                        ['Runs out first', l.min_supply && l.min_days !== null ? `${l.min_supply}, in ${l.min_days.toFixed(1)} days` : NO_STOCKOUT],
                      ]}
                    />
                    <DataTable compact label="Location supply status" head={['Supply', 'Days left', 'Status']}>
                      {d.items.slice(0, 5).map(i => (
                        <tr key={i.supply} className="row" {...act(() => go('fc', { loc: l.id, sup: i.supply }))}>
                          <td>{i.supply}</td>
                          <td className="font-mono tabular-nums">{formatCover(i.days_left)}</td>
                          <td><StatusTag s={i.status} /></td>
                        </tr>
                      ))}
                    </DataTable>
                  </Card>
                  <div className="grid gap-4 min-w-0">
{d.why_at_risk && <Card title="Why it is at risk"><WhyAtRisk why={d.why_at_risk} /></Card>}
                  <Card title="Most urgent supply in the dispatch plan" accent><InsightPanel i={d.insight} /></Card>
</div>
                </>
              )
            }}
          </Async>
        )}

        {sel.kind === 'rt' && activeRoute && (
          <Card title={`${activeRoute.id} in detail`}>
            <div className="mb-2 flex flex-wrap items-center gap-2">{!activeRoute.feasible && <Tag tone="cr">Cannot be used: {blockedText(activeRoute)}</Tag>}<LevelTag level={activeRoute.risk_level} /></div>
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
                ['Vehicle capacity', `${fx(activeRoute.vehicle_capacity)} scenario units at ${activeRoute.depot}`],
                ['Route risk', <span style={{ color: riskColor(activeRoute.risk) }}>{Math.round(activeRoute.risk * 100)} / 100</span>],
                ['PostGIS polyline length', activeRoute.geo_length_km ? `${activeRoute.geo_length_km} km (straight-line, on the spheroid)` : '—'],
              ]}
            />
            <Note>Route risk = 0.25 × road + 0.25 × weather + 0.30 × terrain + 0.20 × distance factor. Terrain also lowers speed, raising ETA.</Note>
          </Card>
        )}
        {sel.kind === 'rt' && !activeRoute && <Async state={routes}>{() => <Card>Unknown route.</Card>}</Async>}
      </div>

      <Card title="All corridors">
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
                  <td>{r.feasible ? <LevelTag level={r.risk_level} /> : <Tag tone="cr">{blockedText(r)}</Tag>}</td>
                </tr>
              ))}
            </DataTable>
          )}
        </Async>
      </Card>
    </div>
  )
}
