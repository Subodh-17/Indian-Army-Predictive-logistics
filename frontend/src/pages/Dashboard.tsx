import { useCallback, useEffect, useMemo, useState } from 'react'
import { useApi } from '../api'
import { useApp } from '../state'
import type { DashboardSummary, InvItem } from '../types'
import { fx, statusGlyph, utcDate, utcStamp } from '../format'
import { DecisionCard } from '../components/DecisionCard'
import { FreshnessStamp } from '../components/FreshnessStamp'
import LogisticsMap from '../components/LogisticsMap'
import { Async, Btn, DataTable, EmptyState, Metric, PageHeader, Panel, Tag } from '../components/ui'
import { DashboardLegacyFallback } from '../components/DashboardLegacyFallback'
import { shouldUseLegacyDashboardFallback } from '../dashboardFallback'

function heatCellClass(status: string): string {
  if (status === 'CRITICAL') return 'bg-cr/15 text-cr border-cr/40'
  if (status === 'WARNING') return 'bg-wr/15 text-wr border-wr/40'
  return 'bg-ok/10 text-ok border-ok/30'
}

export default function Dashboard() {
  const { route, navigate, sq, refreshKey, go, scenarioActive, resetScenario, setHeaderMeta } = useApp()
  const summary = useApi<DashboardSummary>('/api/dashboard/summary' + (sq ? sq + '&' : '?') + 'limit=20', refreshKey)
  const [mobileMapOpen, setMobileMapOpen] = useState(false)

  // The selection lives in the URL (/dashboard?loc=&route=) so it survives reload and can be shared. It replaces the
  // current history entry rather than pushing one per click, and keeps the applied scenario.
  const urlLoc = route.view === 'dash' ? route.loc ?? null : null
  const urlRoute = route.view === 'dash' ? route.route ?? null : null
  const setSelection = useCallback((loc: string | null, rt: string | null) => {
    navigate({ view: 'dash', loc: loc ?? undefined, route: rt ?? undefined }, { replace: true, preserveScroll: true })
  }, [navigate])

  useEffect(() => {
    const d = summary.data
    if (!d) return
    setHeaderMeta({
      critical: Number(d.kpis.critical_locations ?? 0),
      modelId: d.model.id,
      modelFamily: d.model.family,
      fallbackReason: d.model.fallback_reason,
      freshness: d.freshness,
    })
  }, [summary.data, setHeaderMeta])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && (urlLoc || urlRoute)) setSelection(null, null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [urlLoc, urlRoute, setSelection])

  const matrixData = useMemo(() => {
    const items = summary.data?.inventory_matrix ?? []
    const locs = Array.from(new Set(items.map(i => i.location)))
    const sups = Array.from(new Set(items.map(i => i.supply)))
    const lookup = new Map<string, InvItem>()
    for (const item of items) lookup.set(`${item.location}|${item.supply}`, item)
    return { locs, sups, lookup }
  }, [summary.data])

  return (
    <div>
      <PageHeader
        title="Dashboard"
        subtitle={
          scenarioActive
            ? 'Weighted forecast, inventory risk, dispatch priorities, and corridor capacity under active scenario.'
            : 'Scenario-weighted operational summary across forward locations, corridors, and transport fleet.'
        }
        action={
          <div className="flex flex-wrap items-center gap-2">
            {summary.data?.freshness && (
              <FreshnessStamp
                historyThrough={summary.data.freshness.history_through}
                forecastsGeneratedAt={summary.data.freshness.forecasts_generated_at}
              />
            )}
            {scenarioActive && (
              <Btn onClick={resetScenario} data-testid="dash-reset-scenario">
                Clear scenario
              </Btn>
            )}
          </div>
        }
      />

      {summary.error && !summary.data && shouldUseLegacyDashboardFallback(summary.error) ? (
        <DashboardLegacyFallback />
      ) : (
        <Async state={summary} what="operational summary">
        {data => {
          const k = data.kpis
          const forwardCount = data.locations.filter(l => l.kind === 'FORWARD').length
          const criticalCount = Number(k.critical_locations ?? 0)
          const shortfallUnits = Number(k.supplies_at_risk_units ?? 0)
          const criticalItems = Number(k.critical_shortages ?? 0)
          const topDecision = data.decisions[0]
          // Ignore ids in the URL that this data set does not contain.
          const selectedLoc = urlLoc && data.locations.some(l => l.id === urlLoc) ? urlLoc : null
          const selectedRoute = urlRoute && data.routes.some(r => r.id === urlRoute) ? urlRoute : null
          const visibleDecisions = selectedLoc
            ? data.decisions.filter(d => d.location === selectedLoc)
            : data.decisions
          const focusLoc = selectedLoc ?? topDecision?.location ?? null
          const activeDecision = visibleDecisions[0] ?? data.decisions.find(d => d.location === focusLoc) ?? null
          const activeRouteId = selectedRoute ?? activeDecision?.route_id ?? null

          return (
            <div className="space-y-3">
              {/* Header 4-metric KPI strip */}
              <div className="grid gap-3 grid-cols-2 lg:grid-cols-4" data-testid="dashboard-kpis">
                <Metric
                  label="Critical locations"
                  value={`${criticalCount} of ${forwardCount}`}
                  sub={
                    criticalCount > 0
                      ? data.locations.filter(l => l.kind === 'FORWARD' && l.status === 'CRITICAL').map(l => l.id).join(', ')
                      : 'All forward bases within safety band'
                  }
                  tone={criticalCount > 0 ? 'cr' : 'ok'}
                />
                <Metric
                  label="Soonest stockout"
                  value={topDecision ? `${topDecision.days_cover.toFixed(1)} d` : '—'}
                  sub={
                    topDecision
                      ? `${topDecision.location} · ${topDecision.supply} (${utcDate(topDecision.stockout_date)})`
                      : 'No imminent stockout'
                  }
                  tone={topDecision ? (topDecision.status === 'CRITICAL' ? 'cr' : topDecision.status === 'WARNING' ? 'wr' : 'ok') : 'ok'}
                />
                <Metric
                  label="14-day shortfall"
                  value={fx(shortfallUnits)}
                  unit="units"
                  sub={`${fx(criticalItems)} critical positions`}
                  tone={shortfallUnits > 0 ? 'cr' : 'ok'}
                />
                <Metric
                  label="Transport short"
                  value={fx(data.transport.short_units)}
                  unit="units"
                  sub={`${fx(data.transport.committed_units)} committed / ${fx(data.transport.available_units)} available`}
                  tone={data.transport.short_units > 0 ? 'wr' : 'ok'}
                />
              </div>

              {/* Section A (Decisions needed) + Section B (Situation map) */}
              <div className="grid gap-3 grid-cols-1 lg:grid-cols-12 items-start">
                <Panel
                  title={`A · Decisions needed${selectedLoc ? ` · ${selectedLoc}` : ''}`}
                  className="lg:col-span-7"
                  action={
                    <div className="flex items-center gap-2">
                      {(selectedLoc || selectedRoute) && (
                        <Btn onClick={() => setSelection(null, null)} className="text-xs px-2 py-1">
                          Clear filter (Esc)
                        </Btn>
                      )}
                      <span className="font-mono text-xs text-mu">
                        {visibleDecisions.length} of {data.decisions.length} prioritized
                      </span>
                    </div>
                  }
                >
                  <div className="space-y-2.5" data-testid="decisions-list">
                    {visibleDecisions.slice(0, 7).map(item => (
                      <DecisionCard
                        key={`${item.location}|${item.supply}`}
                        item={item}
                        selected={selectedLoc === item.location}
                        onOpenMap={(loc: string, routeId?: string | null) => go('gis', { loc, route: routeId ?? undefined })}
                        onOpenForecast={(loc: string, sup: string) => go('fc', { loc, sup })}
                      />
                    ))}
                    {!visibleDecisions.length && (
                      <EmptyState
                        title={selectedLoc ? `No prioritized dispatches for ${selectedLoc}` : 'No immediate dispatches required'}
                        detail={
                          selectedLoc
                            ? 'Select another marker on the map or clear the filter to inspect all ranked locations.'
                            : 'All monitored locations hold sufficient days of cover.'
                        }
                        action={selectedLoc ? <Btn onClick={() => setSelection(null, null)}>Show all decisions</Btn> : undefined}
                      />
                    )}
                  </div>
                </Panel>

                <Panel
                  title="B · Situation map"
                  className="lg:col-span-5"
                  action={
                    <div className="flex items-center gap-2">
                      <Btn className="md:hidden" onClick={() => setMobileMapOpen(v => !v)}>
                        {mobileMapOpen ? 'Hide preview' : 'Preview map'}
                      </Btn>
                      <Btn onClick={() => go('gis', { loc: focusLoc ?? undefined, route: activeRouteId ?? undefined })}>
                        Open Map →
                      </Btn>
                    </div>
                  }
                >
                  <div className={mobileMapOpen ? 'block' : 'hidden md:block'}>
                    <LogisticsMap
                      locs={data.locations}
                      routes={data.routes}
                      height={360}
                      selectedLocId={focusLoc}
                      focus={{
                        selected: activeRouteId,
                        alternatives: [],
                        source: activeDecision?.depot ?? undefined,
                        dest: focusLoc ?? undefined,
                      }}
                      onSelectLoc={id => setSelection(selectedLoc === id ? null : id, null)}
                      onSelectRoute={id => setSelection(selectedLoc, id)}
                    />
                  </div>
                  {!mobileMapOpen && (
                    <div className="md:hidden text-sm text-soft space-y-2 py-1">
                      <p className="m-0">
                        {criticalCount > 0
                          ? `${criticalCount} critical forward bases monitored across ${data.routes.length} scenario corridors.`
                          : `Monitoring ${forwardCount} forward bases and ${data.routes.length} scenario corridors.`}
                      </p>
                      <div className="flex flex-wrap gap-2">
                        {data.locations.filter(l => l.kind === 'FORWARD').map(l => (
                          <Btn key={l.id} onClick={() => go('gis', { loc: l.id })}>
                            {l.id} ({statusGlyph(l.status)})
                          </Btn>
                        ))}
                      </div>
                    </div>
                  )}
                </Panel>
              </div>

              {/* Section C · Risk by location x supply */}
              <Panel
                title="C · Risk by location × supply"
                action={
                  <div className="flex flex-wrap items-center gap-3 text-xs font-mono text-mu">
                    <span>Click cell → Forecast</span>
                    <Btn onClick={() => go('inv')}>Open Inventory →</Btn>
                  </div>
                }
              >
                {/* Tablet + Desktop compact heat matrix */}
                <div className="hidden md:block" data-testid="risk-matrix">
                  <div className="overflow-x-auto border border-ln rounded bg-bg/40">
                    <table className="compact border-collapse w-full">
                      <thead>
                        <tr>
                          <th className="sticky left-0 z-10 bg-ins">Location</th>
                          {matrixData.sups.map(s => (
                            <th key={s} className="text-center whitespace-nowrap">{s}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {matrixData.locs.map(loc => (
                          <tr key={loc}>
                            <td className="sticky left-0 z-10 bg-pn border-r border-ln font-mono font-semibold whitespace-nowrap">
                              <button
                                type="button"
                                onClick={() => go('inv', { loc })}
                                className="text-tx hover:text-act underline decoration-ln bg-transparent border-0 p-0 font-mono text-sm cursor-pointer"
                              >
                                {loc}
                              </button>
                            </td>
                            {matrixData.sups.map(sup => {
                              const cell = matrixData.lookup.get(`${loc}|${sup}`)
                              if (!cell) return <td key={sup} className="text-center text-mu">—</td>
                              return (
                                <td key={sup} className="p-1 text-center">
                                  <button
                                    type="button"
                                    onClick={() => go('fc', { loc, sup })}
                                    title={`${loc} · ${sup}: ${cell.days_left.toFixed(1)} d cover (${cell.status})`}
                                    className={`w-full px-1.5 py-1 rounded border text-xs font-mono tabular-nums cursor-pointer transition-colors hover:border-ac ${heatCellClass(cell.status)}`}
                                  >
                                    {cell.days_left.toFixed(1)}d {statusGlyph(cell.status)}
                                  </button>
                                </td>
                              )
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Mobile compact location cards (< 768px) */}
                <div className="md:hidden grid gap-2" data-testid="risk-matrix-mobile">
                  {matrixData.locs.map(loc => {
                    const rowItems = matrixData.sups
                      .map(sup => matrixData.lookup.get(`${loc}|${sup}`))
                      .filter((x): x is InvItem => Boolean(x))
                      .sort((a, b) => a.days_left - b.days_left)
                    const flagged = rowItems.filter(x => x.status !== 'NORMAL').slice(0, 4)
                    return (
                      <div key={loc} className="border border-ln rounded p-2.5 bg-ins/60 space-y-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-base text-tx">{loc}</span>
                          <Btn onClick={() => go('inv', { loc })}>Inventory →</Btn>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {(flagged.length ? flagged : rowItems.slice(0, 3)).map(cell => (
                            <button
                              key={cell.supply}
                              type="button"
                              onClick={() => go('fc', { loc, sup: cell.supply })}
                              className={`min-h-[44px] px-2.5 py-1 rounded border text-xs font-mono cursor-pointer ${heatCellClass(cell.status)}`}
                            >
                              {cell.supply}: {cell.days_left.toFixed(1)}d ({statusGlyph(cell.status)})
                            </button>
                          ))}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </Panel>

              {/* Section D (Transport capacity) + Section E (Recent events) */}
              <div className="grid gap-3 grid-cols-1 lg:grid-cols-2 items-start">
                <Panel
                  title="D · Transport capacity"
                  action={<Btn onClick={() => go('sim')}>Adjust in Simulation →</Btn>}
                >
                  <div className="grid grid-cols-3 gap-2 mb-3 text-center" data-testid="transport-summary">
                    <div className="border border-ln rounded p-2 bg-ins/60">
                      <span className="block font-mono text-xs text-mu uppercase">Available</span>
                      <span className="block font-mono text-md font-semibold tabular-nums text-tx">{fx(data.transport.available_units)} u</span>
                    </div>
                    <div className="border border-ln rounded p-2 bg-ins/60">
                      <span className="block font-mono text-xs text-mu uppercase">Committed</span>
                      <span className="block font-mono text-md font-semibold tabular-nums text-ok">{fx(data.transport.committed_units)} u</span>
                    </div>
                    <div className="border border-ln rounded p-2 bg-ins/60">
                      <span className="block font-mono text-xs text-mu uppercase">Short</span>
                      <span className={`block font-mono text-md font-semibold tabular-nums ${data.transport.short_units > 0 ? 'text-cr' : 'text-ok'}`}>
                        {fx(data.transport.short_units)} u
                      </span>
                    </div>
                  </div>
                  <div className="hidden md:block">
                    <DataTable compact label="Vehicle fleet capacity" head={['Vehicle', 'Depot', 'Type', 'Effective cap.', 'State']}>
                      {data.vehicles.map(v => (
                        <tr key={v.id}>
                          <td className="font-mono font-semibold">{v.id}</td>
                          <td className="font-mono">{v.depot_id}</td>
                          <td>{v.vehicle_type}</td>
                          <td className="font-mono tabular-nums">{fx(v.effective_capacity)}</td>
                          <td><Tag tone={v.available ? 'ok' : 'cr'}>{v.available ? 'AVAILABLE' : 'UNAVAILABLE'}</Tag></td>
                        </tr>
                      ))}
                    </DataTable>
                  </div>
                  <div className="md:hidden space-y-1.5 text-sm">
                    {data.vehicles.map(v => (
                      <div key={v.id} className="flex items-center justify-between border border-ln rounded px-2.5 py-2 bg-ins/50">
                        <div>
                          <div className="font-mono font-semibold text-tx">{v.id} · {v.depot_id}</div>
                          <div className="text-xs text-mu">{v.vehicle_type} · {fx(v.effective_capacity)} u</div>
                        </div>
                        <Tag tone={v.available ? 'ok' : 'cr'}>{v.available ? 'AVAIL' : 'DOWN'}</Tag>
                      </div>
                    ))}
                  </div>
                </Panel>

                <Panel
                  title="E · Recent inventory events"
                  action={<Btn onClick={() => go('inv')}>Open Inventory →</Btn>}
                >
                  <div className="hidden md:block" data-testid="events-panel">
                    <DataTable compact label="Recent inventory events" head={['Timestamp (UTC)', 'Location · Supply', 'Event', 'Qty', 'After']}>
                      {data.recent_events.slice(0, 8).map(e => (
                        <tr key={e.id}>
                          <td className="font-mono text-xs text-mu whitespace-nowrap">{utcStamp(e.event_time)}</td>
                          <td><span className="font-mono">{e.location_id}</span> · {e.supply_id}</td>
                          <td><Tag>{e.event_type}</Tag></td>
                          <td className="font-mono tabular-nums">{fx(e.quantity)}</td>
                          <td className="font-mono tabular-nums">{fx(e.stock_after)}</td>
                        </tr>
                      ))}
                      {!data.recent_events.length && (
                        <tr><td colSpan={5} className="text-mu">No recent events recorded.</td></tr>
                      )}
                    </DataTable>
                  </div>
                  <div className="md:hidden space-y-1.5 text-sm">
                    {data.recent_events.slice(0, 5).map(e => (
                      <div key={e.id} className="border border-ln rounded px-2.5 py-2 bg-ins/50">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-semibold">{e.location_id} · {e.supply_id}</span>
                          <Tag>{e.event_type}</Tag>
                        </div>
                        <div className="text-xs text-mu font-mono mt-1">
                          {utcStamp(e.event_time)} · Qty {fx(e.quantity)} → Stock {fx(e.stock_after)}
                        </div>
                      </div>
                    ))}
                  </div>
                </Panel>
              </div>
            </div>
          )
        }}
        </Async>
      )}
    </div>
  )
}
