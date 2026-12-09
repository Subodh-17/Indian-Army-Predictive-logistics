import { useEffect, useState } from 'react'
import { useApi } from '../api'
import { fx } from '../format'
import { useApp } from '../state'
import { usePalette } from '../theme'
import type { Dashboard as LegacyDashboard, Loc, Route } from '../types'
import { LineChartBox, type Pt } from './Charts'
import LogisticsMap from './LogisticsMap'
import { Async, Btn, DataTable, EmptyState, KV, KpiGrid, Metric, Panel, Tag } from './ui'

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
  const { sq, refreshKey, go, setHeaderMeta } = useApp()
  const pal = usePalette()
  const dash = useApi<LegacyDashboard>('/api/dashboard' + sq, refreshKey)
  const locs = useApi<Loc[]>('/api/locations' + sq, refreshKey)
  const routes = useApi<Route[]>('/api/routes' + sq, refreshKey)
  const [selectedLoc, setSelectedLoc] = useState<string | null>(null)
  const [selectedRoute, setSelectedRoute] = useState<string | null>(null)

  useEffect(() => {
    const d = dash.data
    if (!d) return
    setHeaderMeta({
      critical: asNum(d.kpis.critical_locations) ?? 0,
    })
  }, [dash.data, setHeaderMeta])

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
          <Tag tone="info">Live API bridge</Tag>
          <span>
            Compatibility mode — showing live data from the currently deployed API. The consolidated dashboard will return after the backend release.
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
          const suppliesAtRisk = asNum(k.supplies_at_risk_units)
          const capacityDeficit = asNum(k.capacity_deficit)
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
                  unit="units"
                  sub={
                    capacityDeficit && capacityDeficit > 0
                      ? `Need ${fx(asNum(k.transport_need))} · deficit ${fx(capacityDeficit)}`
                      : `Need ${fx(asNum(k.transport_need))} · sufficient`
                  }
                  tone={capacityDeficit && capacityDeficit > 0 ? 'wr' : 'ok'}
                />
                <Metric
                  label="Supplies at risk"
                  value={fx(suppliesAtRisk)}
                  unit="units"
                  sub="14-day projected shortfall"
                  tone={suppliesAtRisk && suppliesAtRisk > 0 ? 'cr' : 'ok'}
                />
                <Metric
                  label="Risk index"
                  value={riskIdx !== null ? `${fx(riskIdx)} / 100` : '—'}
                  sub={String(k.risk_band ?? '—')}
                  tone={riskTone(k.risk_level)}
                />
              </KpiGrid>

              <div className="grid gap-4 grid-cols-1 lg:grid-cols-12 items-start">
                <Panel
                  title="Situation map"
                  meta="Live locations and corridor telemetry"
                  className="lg:col-span-7"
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

                <Panel
                  title="Demand forecast"
                  meta={d.scenario_active ? 'All locations · scenario adjusted' : 'All locations · baseline vs predicted'}
                  className="lg:col-span-5"
                  action={<Btn onClick={() => go('fc')}>Open Forecast →</Btn>}
                >
                  {d.forecast_chart.length > 0 ? (
                    <LineChartBox
                      zoom
                      height={360}
                      data={d.forecast_chart as Pt[]}
                      lines={[
                        { key: 'actual', name: 'Actual', color: pal.tx },
                        { key: 'forecast', name: d.scenario_active ? 'Predicted (scenario)' : 'Predicted', color: pal.accent, dashed: true },
                      ]}
                      label="Demand forecast across all locations"
                    />
                  ) : (
                    <EmptyState title="No forecast points available" detail="The API returned an empty forecast series." />
                  )}
                </Panel>
              </div>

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
