import { useState } from 'react'
import { useApi } from '../api'
import { fx } from '../format'
import { useApp } from '../state'
import type { Dashboard as LegacyDashboard, Loc, Route } from '../types'
import LogisticsMap from './LogisticsMap'
import { Async, Btn, DataTable, KV, KpiGrid, Metric, Panel, Tag } from './ui'

function riskTone(level: unknown): 'cr' | 'wr' | 'ok' | '' {
  return level === 'cr' || level === 'wr' || level === 'ok' ? level : ''
}

function asNum(value: number | string | undefined): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : null
  }
  return null
}

/**
 * Narrow compatibility view used strictly when GET /api/dashboard/summary returns HTTP 404
 * against an older backend deployment. Fetches live data from /api/dashboard, /api/locations,
 * and /api/routes without fabricated metrics.
 */
export function DashboardLegacyFallback() {
  const { sq, refreshKey, go } = useApp()
  const dash = useApi<LegacyDashboard>('/api/dashboard' + sq, refreshKey)
  const locs = useApi<Loc[]>('/api/locations' + sq, refreshKey)
  const routes = useApi<Route[]>('/api/routes' + sq, refreshKey)
  const [selectedLoc, setSelectedLoc] = useState<string | null>(null)
  const [selectedRoute, setSelectedRoute] = useState<string | null>(null)

  const activeLoc = selectedLoc && locs.data?.some(l => l.id === selectedLoc) ? selectedLoc : null
  const activeRoute = selectedRoute && routes.data?.some(r => r.id === selectedRoute) ? selectedRoute : null

  return (
    <div className="space-y-4" data-testid="dashboard-legacy-fallback">
      <div
        role="status"
        data-testid="compatibility-notice"
        className="panel border-info/40 bg-info/10 px-4 py-3 flex flex-wrap items-center justify-between gap-2"
      >
        <div className="flex flex-wrap items-center gap-2 text-sm text-tx min-w-0">
          <Tag tone="info">Compatibility mode</Tag>
          <span>
            The server runs an older version than this page, so you see the earlier dashboard layout. The figures come from the same database.
          </span>
        </div>
        <Btn
          onClick={() => {
            dash.reload()
            locs.reload()
            routes.reload()
          }}
          className="text-xs px-2.5 py-1 shrink-0"
        >
          Refresh data
        </Btn>
      </div>

      <Async state={dash} what="dashboard telemetry">
        {d => {
          const k = d.kpis
          const criticalShortages = asNum(k.critical_shortages)
          const warningLocs = asNum(k.warning_locations)
          const criticalLocs = asNum(k.critical_locations)
          const riskIdx = asNum(k.risk_index)

          return (
            <div className="space-y-4">
              <KpiGrid>
                <Metric
                  label="Locations"
                  value={fx(asNum(k.locations))}
                  sub={`${fx(asNum(k.depots))} depots · ${fx(asNum(k.forward))} forward`}
                />
                <Metric
                  label="Critical shortages"
                  value={fx(criticalShortages)}
                  unit="items"
                  sub="items < 3 d cover"
                  tone={criticalShortages && criticalShortages > 0 ? 'cr' : 'ok'}
                />
                <Metric
                  label="Warning locations"
                  value={fx(warningLocs)}
                  sub={`${fx(criticalLocs)} critical`}
                  tone={criticalLocs && criticalLocs > 0 ? 'cr' : warningLocs && warningLocs > 0 ? 'wr' : 'ok'}
                />
                <Metric
                  label="Vehicles available"
                  value={`${fx(asNum(k.vehicles_available))} / ${fx(asNum(k.vehicles_total))}`}
                  sub="fleet readiness"
                />
                <Metric
                  label="Transport capacity"
                  value={fx(asNum(k.transport_capacity))}
                  unit="scenario units"
                  sub="what the available vehicles can carry"
                />
                <Metric
                  label="Risk index"
                  value={riskIdx !== null ? `${fx(riskIdx)} / 100` : '—'}
                  sub={String(k.risk_band ?? '—')}
                  tone={riskTone(k.risk_level)}
                />
              </KpiGrid>

                <Panel
                  title="Situation map"
                  meta="Locations and corridors in the illustrative scenario"
                  action={
                    <Btn onClick={() => go('gis', { loc: activeLoc ?? undefined, route: activeRoute ?? undefined })}>
                      Open Map →
                    </Btn>
                  }
                >
                  <Async state={locs} what="locations">
                    {locList => (
                      <Async state={routes} what="routes">
                        {routeList => (
                          <LogisticsMap
                            locs={locList}
                            routes={routeList}
                            height={360}
                            selectedLocId={activeLoc}
                            focus={activeRoute ? { selected: activeRoute, alternatives: [] } : undefined}
                            onSelectLoc={id => {
                              setSelectedLoc(prev => (prev === id ? null : id))
                              setSelectedRoute(null)
                            }}
                            onSelectRoute={id => setSelectedRoute(prev => (prev === id ? null : id))}
                          />
                        )}
                      </Async>
                    )}
                  </Async>
                </Panel>

              <div className="grid gap-4 grid-cols-1 lg:grid-cols-12 items-start">
                <Panel title="System status" className="lg:col-span-7">
                  <DataTable compact label="System engine status" head={['Engine', 'State', 'Detail']}>
                    {d.system_status.map(item => (
                      <tr key={item.engine}>
                        <td className="font-medium">{item.engine}</td>
                        <td>
                          <Tag tone={item.ok ? 'ok' : 'cr'}>{item.ok ? 'OPERATIONAL' : 'DEGRADED'}</Tag>
                        </td>
                        <td className="text-soft">{item.detail}</td>
                      </tr>
                    ))}
                  </DataTable>
                </Panel>

                <Panel title="Data coverage" className="lg:col-span-5">
                  <KV
                    rows={Object.entries(d.data_coverage).map(([key, val]) => [
                      key.replace(/_/g, ' '),
                      <span key={key} className="font-mono tabular-nums">{fx(val)}</span>,
                    ])}
                  />
                </Panel>
              </div>

              {d.pipeline.length > 0 && (
                <Panel title="Decision support pipeline">
                  <div className="grid gap-2.5 grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
                    {d.pipeline.map((stage, idx) => (
                      <div key={stage.stage} className="border border-ln bg-pn2/70 rounded px-3 py-2 min-w-0">
                        <div className="font-mono text-xs text-mu">STAGE 0{idx + 1}</div>
                        <div className="text-sm font-semibold text-tx mt-0.5">{stage.stage}</div>
                        <div className="text-xs text-soft mt-0.5">{stage.detail}</div>
                      </div>
                    ))}
                  </div>
                </Panel>
              )}
            </div>
          )
        }}
      </Async>
    </div>
  )
}
