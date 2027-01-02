import { useCallback, useEffect, useMemo, useState } from 'react'
import { useApi } from '../api'
import { useApp } from '../state'
import type { DashboardSummary, InvItem } from '../types'
import { fx, NO_STOCKOUT, statusGlyph, utcDate, utcStamp } from '../format'
import { barPct, cutOffText, planCounts, positionsText, situationText, soonestStockouts, supplyPlan } from '../insights'
import { UNMET_TEXT } from '../recommend'
import { DecisionCard } from '../components/DecisionCard'
import { FreshnessStamp } from '../components/FreshnessStamp'
import ReportButton from '../components/ReportButton'
import LogisticsMap from '../components/LogisticsMap'
import RiskMatrix from '../components/RiskMatrix'
import { Async, Btn, DataTable, EmptyState, Meter, Metric, PageHeader, Panel, Tag } from '../components/ui'
import { DashboardLegacyFallback } from '../components/DashboardLegacyFallback'
import { shouldUseLegacyDashboardFallback } from '../dashboardFallback'

const isPhone = window.innerWidth < 768
const DECISIONS_SHOWN = isPhone ? 4 : 6

export default function Dashboard() {
  const { route, navigate, sq, refreshKey, go, scenario, scenarioActive, resetScenario } = useApp()
  const summary = useApi<DashboardSummary>('/api/dashboard/summary' + (sq ? sq + '&' : '?') + 'limit=20', refreshKey)
  const [mobileMapOpen, setMobileMapOpen] = useState(false)
  const [showAll, setShowAll] = useState(false)

  // The selection lives in the URL (/dashboard?loc=&route=) so it survives reload and can be shared. It replaces the
  // current history entry rather than pushing one per click, and keeps the applied scenario.
  const urlLoc = route.view === 'dash' ? route.loc ?? null : null
  const urlRoute = route.view === 'dash' ? route.route ?? null : null
  const setSelection = useCallback(
    (loc: string | null, rt: string | null) => {
      navigate({ view: 'dash', loc: loc ?? undefined, route: rt ?? undefined }, { replace: true, preserveScroll: true })
    },
    [navigate]
  )

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && (urlLoc || urlRoute)) setSelection(null, null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [urlLoc, urlRoute, setSelection])

  const matrixData = useMemo(() => {
    const items = summary.data?.inventory_matrix ?? []
    const locs = Array.from(new Set(items.map((i) => i.location)))
    const sups = Array.from(new Set(items.map((i) => i.supply)))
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
            ? 'What needs a decision under the scenario you applied.'
            : 'What needs a decision, and what the current plan can and cannot cover.'
        }
        action={
          <span className="flex flex-wrap gap-2">
            {scenarioActive && (
              <Btn onClick={resetScenario} data-testid="dash-reset-scenario">
                Clear scenario
              </Btn>
            )}
            <ReportButton scenario={scenario} />
          </span>
        }
      />

      {summary.error && !summary.data && shouldUseLegacyDashboardFallback(summary.error) ? (
        <DashboardLegacyFallback />
      ) : (
        <Async state={summary} what="operational summary">
          {(data) => {
            const k = data.kpis
            const forwardCount = data.locations.filter((l) => l.kind === 'FORWARD').length
            const criticalCount = Number(k.critical_locations ?? 0)
            const atRisk = data.inventory_matrix.filter((i) => i.status !== 'NORMAL').length
            const criticalItems = Number(k.critical_shortages ?? 0)
            const soonest = soonestStockouts(data.inventory_matrix)
            const first = soonest[0]
            const plan = data.transport
            const supplies = supplyPlan(data)
            const counts = supplies && planCounts(supplies)
            const cutOff = cutOffText(data)
            const available = data.vehicles.filter((v) => v.available && v.effective_capacity > 0).length
            const topDecision = data.decisions[0]
            // Ignore ids in the URL that this data set does not contain.
            const selectedLoc = urlLoc && data.locations.some((l) => l.id === urlLoc) ? urlLoc : null
            const selectedRoute = urlRoute && data.routes.some((r) => r.id === urlRoute) ? urlRoute : null
            const visibleDecisions = selectedLoc ? data.decisions.filter((d) => d.location === selectedLoc) : data.decisions
            const shown = showAll || selectedLoc ? visibleDecisions : visibleDecisions.slice(0, DECISIONS_SHOWN)
            const focusLoc = selectedLoc ?? topDecision?.location ?? null
            const activeDecision = visibleDecisions[0] ?? data.decisions.find((d) => d.location === focusLoc) ?? null
            const activeRouteId = selectedRoute ?? activeDecision?.route_id ?? null

            return (
              <div className="space-y-4">
                {cutOff && (
                  <div
                    role="alert"
                    data-testid="cut-off"
                    className="border border-cr/60 bg-errbg text-errtx px-4 py-2.5 rounded font-semibold"
                  >
                    {cutOff}
                  </div>
                )}
                <section aria-label="Situation" data-testid="situation">
                  <p className="m-0 text-md leading-relaxed text-tx max-w-[90ch]">{situationText(data).join(' ')}</p>
                  <div className="mt-1.5">
                    <FreshnessStamp
                      historyThrough={data.freshness.history_through}
                      forecastsGeneratedAt={data.freshness.forecasts_generated_at}
                      scenarioNow={data.freshness.scenario_now}
                    />
                  </div>
                </section>

                {/* Headline figures */}
                <div className="grid gap-3 grid-cols-2 lg:grid-cols-4" data-testid="dashboard-kpis">
                  <Metric
                    label="Critical locations"
                    value={`${criticalCount} of ${forwardCount}`}
                    sub={
                      criticalCount > 0
                        ? data.locations
                            .filter((l) => l.kind === 'FORWARD' && l.status === 'CRITICAL')
                            .map((l) => l.id)
                            .join(', ')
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

                {/* Decisions, with the map beside them */}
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
                      {shown.map((item) => (
                        <DecisionCard
                          key={`${item.location}|${item.supply}`}
                          item={item}
                          leadDays={matrixData.lookup.get(`${item.location}|${item.supply}`)?.lead_days ?? null}
                          routeFeasible={
                            matrixData.lookup.get(`${item.location}|${item.supply}`)?.route_feasible ??
                            !(item.unmet_reason === 'NO FEASIBLE ROUTE' && !item.allocated)
                          }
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
                        <Btn
                          onClick={() => setShowAll((v) => !v)}
                          aria-expanded={showAll}
                          className="w-full max-md:min-h-[44px]"
                          data-testid="decisions-show-all"
                        >
                          {showAll ? `Show the top ${DECISIONS_SHOWN} only` : `Show all ${visibleDecisions.length} decisions`}
                        </Btn>
                      )}
                    </div>
                  </Panel>

                  <Panel
                    className="lg:col-span-5 lg:sticky lg:top-14"
                    title="Situation map"
                    meta="Select a base to filter the decisions"
                    action={
                      <div className="flex items-center gap-2">
                        <Btn className="md:hidden" onClick={() => setMobileMapOpen((v) => !v)}>
                          {mobileMapOpen ? 'Hide preview' : 'Preview map'}
                        </Btn>
                        <Btn onClick={() => go('gis', { loc: focusLoc ?? undefined, route: activeRouteId ?? undefined })}>Open map</Btn>
                      </div>
                    }
                  >
                    <div className={mobileMapOpen ? 'block' : 'hidden md:block'}>
                      <LogisticsMap
                        locs={data.locations}
                        routes={data.routes}
                        height={isPhone ? 340 : 590}
                        selectedLocId={focusLoc}
                        focus={{
                          selected: activeRouteId,
                          alternatives: [],
                          source: activeDecision?.depot ?? undefined,
                          dest: focusLoc ?? undefined,
                        }}
                        onSelectLoc={(id) => setSelection(selectedLoc === id ? null : id, null)}
                        onSelectRoute={(id) => setSelection(selectedLoc, id)}
                      />
                    </div>
                    {!mobileMapOpen && (
                      <div className="md:hidden text-sm text-soft space-y-2 py-1">
                        <div className="flex flex-wrap gap-2">
                          {data.locations
                            .filter((l) => l.kind === 'FORWARD')
                            .map((l) => (
                              <Btn key={l.id} onClick={() => go('gis', { loc: l.id })}>
                                {statusGlyph(l.status)} {l.id}
                                <span className="sr-only"> {l.status?.toLowerCase()}</span>
                              </Btn>
                            ))}
                        </div>
                      </div>
                    )}
                  </Panel>
                </div>

                <div className="grid gap-3 grid-cols-1 lg:grid-cols-2">
                  <Panel title="Transport plan" action={<Btn onClick={() => go('sim')}>Test in simulation</Btn>}>
                    <div data-testid="transport-summary" className="max-sm:[&_:is(th,td):nth-child(5)]:hidden">
                      {supplies && supplies.length > 0 && (
                        <DataTable
                          compact
                          label="Planned dispatches by supply, in scenario units"
                          head={['Supply', 'Needed', 'Planned', 'Unmet', 'Covered']}
                        >
                          {supplies.map((s) => (
                            <tr key={s.supply}>
                              <td>{s.supply}</td>
                              <td className="tabular-nums">{fx(s.need)}</td>
                              <td className="tabular-nums">{fx(s.allocated)}</td>
                              <td className={`tabular-nums ${s.unmet > 0 ? 'text-cr font-semibold' : 'text-soft'}`}>{fx(s.unmet)}</td>
                              <td className="w-[34%]">
                                <span className="flex items-center gap-2 tabular-nums">
                                  <Meter
                                    className="flex-1 min-w-[40px]"
                                    pct={barPct(s.allocated, s.need)}
                                    tone={s.unmet <= 0 ? 'ok' : s.allocated > 0 ? 'wr' : 'cr'}
                                  />
                                  {Math.round(barPct(s.allocated, s.need))}%
                                </span>
                              </td>
                            </tr>
                          ))}
                        </DataTable>
                      )}
                      <p className="m-0 mt-2 text-sm text-soft">
                        Quantities are in scenario units and are not added across supplies.
                        {plan.unmet_units > 0 && plan.capacity_left_units > 0 && (
                          <>
                            {' '}
                            Some vehicles still have space, but each serves one route, and no open route, vehicle or depot stock fits the
                            remaining needs.
                          </>
                        )}
                      </p>
                      {(plan.critical_below_minimum ?? []).length > 0 && (
                        <ul className="m-0 mt-2 pl-4 list-disc text-sm text-cr" data-testid="below-minimum">
                          {plan.critical_below_minimum?.map((b) => (
                            <li key={b.location + b.supply}>
                              {b.supply} at {b.location}: {fx(b.minimum_unmet)} of the minimum {fx(b.minimum_need)} scenario units missing,
                              because {UNMET_TEXT[b.unmet_reason] ?? b.unmet_reason.toLowerCase()}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </Panel>

                  <Panel
                    title="Fleet"
                    meta={`${available} of ${data.vehicles.length} vehicles available, ${
                      data.vehicles.filter((v) => v.loaded).length
                    } used in this plan`}
                  >
                    <DataTable compact label="Vehicle fleet capacity" head={['Vehicle', 'Depot', 'Route', 'Loaded', 'Used']}>
                      {data.vehicles.map((v) => (
                        <tr key={v.id}>
                          <td title={v.vehicle_type}>{v.id}</td>
                          <td>{v.depot_id}</td>
                          <td>{v.route ?? '—'}</td>
                          <td className="tabular-nums">
                            {v.effective_capacity > 0 ? `${fx(v.loaded ?? 0)} of ${fx(v.effective_capacity)}` : '—'}
                          </td>
                          <td>
                            {v.effective_capacity > 0 ? (
                              <span className="flex items-center gap-2 tabular-nums">
                                <Meter className="flex-1 min-w-[40px]" pct={v.used_pct ?? 0} />
                                {v.used_pct ?? 0}%
                              </span>
                            ) : (
                              <Tag tone="cr">Unavailable</Tag>
                            )}
                          </td>
                        </tr>
                      ))}
                    </DataTable>
                  </Panel>
                </div>

                {/* Risk by location and supply */}
                <RiskMatrix
                  locs={matrixData.locs}
                  sups={matrixData.sups}
                  lookup={matrixData.lookup}
                  onOpenInventory={(loc) => go('inv', loc ? { loc } : undefined)}
                  onOpenForecast={(loc, sup) => go('fc', { loc, sup })}
                />

                <Panel
                  title="Latest stock events"
                  meta="Exercise data: entered by operators or made by the scanner simulator. No hardware is connected."
                  action={<Btn onClick={() => go('inv')}>Open inventory</Btn>}
                >
                  <div className="hidden md:block" data-testid="events-panel">
                    <DataTable
                      compact
                      label="Recent inventory events"
                      head={['Timestamp (UTC)', 'Location · Supply', 'Event', 'Qty', 'After']}
                    >
                      {data.recent_events.slice(0, 8).map((e) => (
                        <tr key={e.id}>
                          <td className="font-mono text-xs text-mu whitespace-nowrap">{utcStamp(e.event_time)}</td>
                          <td>
                            <span className="font-mono">{e.location_id}</span> · {e.supply_id}
                          </td>
                          <td>
                            <Tag>{e.event_type}</Tag>
                          </td>
                          <td className="font-mono tabular-nums">{fx(e.quantity)}</td>
                          <td className="font-mono tabular-nums">{fx(e.stock_after)}</td>
                        </tr>
                      ))}
                      {!data.recent_events.length && (
                        <tr>
                          <td colSpan={5} className="text-mu">
                            No recent events recorded.
                          </td>
                        </tr>
                      )}
                    </DataTable>
                  </div>
                  <div className="md:hidden space-y-1.5 text-sm">
                    {data.recent_events.slice(0, 5).map((e) => (
                      <div key={e.id} className="border border-ln rounded px-2.5 py-2 bg-ins/50">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-semibold">
                            {e.location_id} · {e.supply_id}
                          </span>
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
