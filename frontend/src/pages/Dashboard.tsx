import { useCallback, useEffect, useMemo, useState } from 'react'
import { useApi } from '../api'
import { useApp } from '../state'
import type { DashboardSummary, InvItem } from '../types'
import { formatCover, fx, NO_STOCKOUT, statusGlyph, utcDate, utcStamp } from '../format'
import { cutOffText, planCounts, positionsText, situationText, soonestStockouts, supplyPlan } from '../insights'
import { UNMET_TEXT } from '../recommend'
import { DecisionCard } from '../components/DecisionCard'
import { FreshnessStamp } from '../components/FreshnessStamp'
import ReportButton from '../components/ReportButton'
import LogisticsMap from '../components/LogisticsMap'
import { Async, Btn, DataTable, EmptyState, Metric, PageHeader, Panel, Tag } from '../components/ui'
import { DashboardLegacyFallback } from '../components/DashboardLegacyFallback'
import { shouldUseLegacyDashboardFallback } from '../dashboardFallback'

function heatCellClass(status: string): string {
  if (status === 'CRITICAL') return 'bg-cr/15 text-cr border-cr/40'
  if (status === 'WARNING') return 'bg-wr/15 text-wr border-wr/40'
  return 'bg-ok/10 text-ok border-ok/30'
}

const DECISIONS_SHOWN = 6

export default function Dashboard() {
  const { route, navigate, sq, refreshKey, go, scenario, scenarioActive, resetScenario } = useApp()
  const summary = useApi<DashboardSummary>('/api/dashboard/summary' + (sq ? sq + '&' : '?') + 'limit=20', refreshKey)
  const [mobileMapOpen, setMobileMapOpen] = useState(false)
  const [showAll, setShowAll] = useState(false)

  // The selection lives in the URL (/dashboard?loc=&route=) so it survives reload and can be shared. It replaces the
  // current history entry rather than pushing one per click, and keeps the applied scenario.
  const urlLoc = route.view === 'dash' ? route.loc ?? null : null
  const urlRoute = route.view === 'dash' ? route.route ?? null : null
  const setSelection = useCallback((loc: string | null, rt: string | null) => {
    navigate({ view: 'dash', loc: loc ?? undefined, route: rt ?? undefined }, { replace: true, preserveScroll: true })
  }, [navigate])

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
        subtitle={scenarioActive ? 'What needs a decision under the scenario you applied.' : 'What needs a decision, and what the current plan can and cannot cover.'}
        action={<span className="flex flex-wrap gap-2">{scenarioActive && <Btn onClick={resetScenario} data-testid="dash-reset-scenario">Clear scenario</Btn>}<ReportButton scenario={scenario} /></span>}
      />

      {summary.error && !summary.data && shouldUseLegacyDashboardFallback(summary.error) ? (
        <DashboardLegacyFallback />
      ) : (
        <Async state={summary} what="operational summary">
        {data => {
          const k = data.kpis
          const forwardCount = data.locations.filter(l => l.kind === 'FORWARD').length
          const criticalCount = Number(k.critical_locations ?? 0)
          const atRisk = data.inventory_matrix.filter(i => i.status !== 'NORMAL').length
          const criticalItems = Number(k.critical_shortages ?? 0)
          const soonest = soonestStockouts(data.inventory_matrix)
          const first = soonest[0]
          const plan = data.transport
          const supplies = supplyPlan(data)
          const counts = supplies && planCounts(supplies)
          const cutOff = cutOffText(data)
          const available = data.vehicles.filter(v => v.available && v.effective_capacity > 0).length
          const topDecision = data.decisions[0]
          // Ignore ids in the URL that this data set does not contain.
          const selectedLoc = urlLoc && data.locations.some(l => l.id === urlLoc) ? urlLoc : null
          const selectedRoute = urlRoute && data.routes.some(r => r.id === urlRoute) ? urlRoute : null
          const visibleDecisions = selectedLoc
            ? data.decisions.filter(d => d.location === selectedLoc)
            : data.decisions
          const shown = showAll || selectedLoc ? visibleDecisions : visibleDecisions.slice(0, DECISIONS_SHOWN)
          const focusLoc = selectedLoc ?? topDecision?.location ?? null
          const activeDecision = visibleDecisions[0] ?? data.decisions.find(d => d.location === focusLoc) ?? null
          const activeRouteId = selectedRoute ?? activeDecision?.route_id ?? null

          return (
            <div className="space-y-4">
              {cutOff && <div role="alert" data-testid="cut-off" className="border border-cr/60 bg-errbg text-errtx px-4 py-2.5 rounded font-semibold">{cutOff}</div>}
              <section aria-label="Situation" data-testid="situation">
                <p className="m-0 text-md leading-relaxed text-tx max-w-[90ch]">{situationText(data).join(' ')}</p>
                <div className="mt-1.5"><FreshnessStamp historyThrough={data.freshness.history_through} forecastsGeneratedAt={data.freshness.forecasts_generated_at} scenarioNow={data.freshness.scenario_now} /></div>
              </section>

              {/* Headline figures */}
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
                  value={first && first.days_left !== null ? first.days_left.toFixed(1) : '—'}
                  unit={first && first.days_left !== null ? 'days' : undefined}
                  sub={first && first.stockout_date ? `${positionsText(soonest)}, ${utcDate(first.stockout_date)}` : NO_STOCKOUT}
                  tone={!first || first.status === 'NORMAL' ? 'ok' : first.status === 'WARNING' ? 'wr' : 'cr'}
                />
                <Metric
                  label="Stock positions at risk"
                  value={`${atRisk} of ${data.inventory_matrix.length}`}
                  sub={`${fx(criticalItems)} critical · ${fx(atRisk - criticalItems)} warning`}
                  tone={criticalItems > 0 ? 'cr' : atRisk > 0 ? 'wr' : 'ok'}
                />
                <Metric
                  label="Needs covered in full"
                  value={counts ? `${counts.full} of ${counts.needs}` : '—'}
                  sub={counts ? `${counts.partial} in part · ${counts.none} with no dispatch` : 'See the decisions below'}
                  tone={!counts ? '' : counts.none > 0 ? 'cr' : counts.partial > 0 ? 'wr' : 'ok'}
                />
              </div>

              {/* Decisions, with the map and the transport plan beside them */}
              <div className="grid gap-3 grid-cols-1 lg:grid-cols-12 items-start">
                <Panel
                  title={`Decisions needed${selectedLoc ? ` · ${selectedLoc}` : ''}`}
                  meta="Ranked by urgency, criticality, volume and route"
                  className="lg:col-span-7"
                  action={
                    <div className="flex items-center gap-2">
                      {(selectedLoc || selectedRoute) && (
                        <Btn onClick={() => setSelection(null, null)} className="text-xs px-2 py-1">
                          Clear filter (Esc)
                        </Btn>
                      )}
                      <span className="text-xs text-mu tabular-nums" data-testid="decisions-count">
                        {shown.length} of {data.decisions.length} shown
                      </span>
                    </div>
                  }
                >
                  <div className="space-y-2" data-testid="decisions-list">
                    {shown.map(item => (
                      <DecisionCard
                        key={`${item.location}|${item.supply}`}
                        item={item}
                        leadDays={matrixData.lookup.get(`${item.location}|${item.supply}`)?.lead_days ?? null}
                        routeFeasible={matrixData.lookup.get(`${item.location}|${item.supply}`)?.route_feasible ?? !(item.unmet_reason === 'NO FEASIBLE ROUTE' && !item.allocated)}
                        theoreticalLeadDays={matrixData.lookup.get(`${item.location}|${item.supply}`)?.theoretical_lead_days ?? null}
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
                    {!selectedLoc && visibleDecisions.length > DECISIONS_SHOWN && (
                      <Btn onClick={() => setShowAll(v => !v)} aria-expanded={showAll} className="w-full max-md:min-h-[44px]" data-testid="decisions-show-all">
                        {showAll ? `Show the top ${DECISIONS_SHOWN} only` : `Show all ${visibleDecisions.length} decisions`}
                      </Btn>
                    )}
                  </div>
                </Panel>

                <div className="lg:col-span-5 grid gap-4 min-w-0">
                <Panel
                  title="Situation map"
                  meta="Select a base to filter the decisions"
                  action={
                    <div className="flex items-center gap-2">
                      <Btn className="md:hidden" onClick={() => setMobileMapOpen(v => !v)}>
                        {mobileMapOpen ? 'Hide preview' : 'Preview map'}
                      </Btn>
                      <Btn onClick={() => go('gis', { loc: focusLoc ?? undefined, route: activeRouteId ?? undefined })}>
                        Open map
                      </Btn>
                    </div>
                  }
                >
                  <div className={mobileMapOpen ? 'block' : 'hidden md:block'}>
                    <LogisticsMap
                      locs={data.locations}
                      routes={data.routes}
                      height={340}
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

                <Panel title="Transport plan" action={<Btn onClick={() => go('sim')}>Test in simulation</Btn>}>
                  <div data-testid="transport-summary">
                    {supplies && supplies.length > 0 && (
                      <DataTable compact label="Planned dispatches by supply, in scenario units" head={['Supply', 'Needed', 'Planned', 'Unmet']}>
                        {supplies.map(s => (
                          <tr key={s.supply}>
                            <td>{s.supply}</td>
                            <td className="tabular-nums">{fx(s.need)}</td>
                            <td className="tabular-nums">{fx(s.allocated)}</td>
                            <td className={`tabular-nums ${s.unmet > 0 ? 'text-cr font-semibold' : 'text-soft'}`}>{fx(s.unmet)}</td>
                          </tr>
                        ))}
                      </DataTable>
                    )}
                    <p className="m-0 mt-2 text-sm text-soft">
                      Quantities are in scenario units and are not added across supplies.{plan.unmet_units > 0 && plan.capacity_left_units > 0 && <> Some vehicles still have space, but each serves one route, and no open route, vehicle or depot stock fits the remaining needs.</>}
                    </p>
                    {(plan.critical_below_minimum ?? []).length > 0 && (
                      <ul className="m-0 mt-2 pl-4 list-disc text-sm text-cr" data-testid="below-minimum">
                        {plan.critical_below_minimum?.map(b => (
                          <li key={b.location + b.supply}>{b.supply} at {b.location}: {fx(b.minimum_unmet)} of the minimum {fx(b.minimum_need)} scenario units missing, because {UNMET_TEXT[b.unmet_reason] ?? b.unmet_reason.toLowerCase()}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                  <details className="mt-3 text-sm">
                    <summary className="cursor-pointer text-tx py-1">Fleet: {available} of {data.vehicles.length} vehicles available, {data.vehicles.filter(v => v.loaded).length} used in this plan</summary>
                    <div className="mt-2">
                      <DataTable compact label="Vehicle fleet capacity" head={['Vehicle', 'Depot', 'Route', 'Loaded', 'Used']}>
                        {data.vehicles.map(v => (
                          <tr key={v.id}>
                            <td title={v.vehicle_type}>{v.id}</td>
                            <td>{v.depot_id}</td>
                            <td>{v.route ?? '—'}</td>
                            <td className="tabular-nums whitespace-nowrap">{fx(v.loaded ?? 0)} of {fx(v.effective_capacity)}</td>
                            <td>{v.effective_capacity > 0 ? <span className="tabular-nums">{v.used_pct ?? 0}%</span> : <Tag tone="cr">Unavailable</Tag>}</td>
                          </tr>
                        ))}
                      </DataTable>
                    </div>
                  </details>
                </Panel>
                </div>
              </div>

              {/* Risk by location and supply */}
              <Panel
                title="Days of stock left, by base and supply"
                meta="C critical · W warning · O normal. Select a cell to open its forecast."
                action={<Btn onClick={() => go('inv')}>Open inventory</Btn>}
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
                                className="text-tx hover:text-act underline decoration-ln bg-transparent border-0 p-0 min-h-[24px] font-mono text-sm cursor-pointer"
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
                                    title={`${loc} · ${sup}: ${formatCover(cell.days_left)} d cover (${cell.status})`}
                                    className={`w-full px-1.5 py-1 rounded border text-xs font-mono tabular-nums cursor-pointer transition-colors hover:border-ac ${heatCellClass(cell.status)}`}
                                  >
                                    {formatCover(cell.days_left)}d {statusGlyph(cell.status)}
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
                      .sort((a, b) => (a.days_left ?? Infinity) - (b.days_left ?? Infinity))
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
                              {cell.supply}: {formatCover(cell.days_left)}d ({statusGlyph(cell.status)})
                            </button>
                          ))}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </Panel>

              <Panel
                title="Latest stock events"
                meta="Exercise data: entered by operators or made by the scanner simulator. No hardware is connected."
                action={<Btn onClick={() => go('inv')}>Open inventory</Btn>}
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
                  {!data.recent_events.length && <p className="m-0 text-mu">No recent events recorded.</p>}
                </div>
              </Panel>
            </div>
          )
        }}
        </Async>
      )}
    </div>
  )
}
