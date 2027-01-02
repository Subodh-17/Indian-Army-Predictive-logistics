import { useEffect, useMemo, useState } from 'react'
import { useApi, useCatalog } from '../api'
import IotControls from '../components/IotControls'
import IotFlow, { type FlowState } from '../components/IotFlow'
import StockEntry from '../components/StockEntry'
import { useApp } from '../state'
import { usePalette } from '../theme'
import {
  Async,
  Btn,
  act,
  Card,
  DataTable,
  EmptyState,
  GridHalf,
  KV,
  Meter,
  PageHeader,
  Panel,
  SearchInput,
  StatusTag,
  Tag,
} from '../components/ui'
import { LineChartBox } from '../components/Charts'
import { formatCover, fx, NO_STOCKOUT, plainFallback, utcDate, utcStamp } from '../format'
import { barPct, countByStatus, sortInventory, statusReason, stockoutRows, type SortKey } from '../insights'
import { tone } from '../recommend'
import type { Allocation, InvItem, IotEvent, Status } from '../types'

interface Proj {
  days: number[]
  projected_stock: number[]
  safety_stock: number
  days_left: number | null
}

const COLUMNS: [SortKey, string][] = [
  ['location', 'Location'],
  ['supply', 'Supply'],
  ['days_left', 'Days left'],
  ['stock', 'Stock'],
  ['safety_stock', 'Safety stock'],
  ['daily_use', 'Daily use'],
  ['shortage_14d', 'Short in 14 d'],
  ['status', 'Risk'],
]
const COVER_SCALE = 14 // days shown on the cover bars: the horizon of the risk rules

function CoverBar({ i }: { i: InvItem }) {
  const pct = i.days_left === null ? (i.status === 'NORMAL' ? 100 : 0) : barPct(i.days_left, COVER_SCALE)
  const mark = i.route_feasible !== false && i.lead_days !== null ? Math.min(100, (i.lead_days / COVER_SCALE) * 100) : undefined
  return <Meter pct={pct} mark={mark} tone={tone(i.status)} className="w-full" />
}

export default function Inventory() {
  const pal = usePalette()
  const { route, navigate, go, sq, refreshKey, refresh } = useApp()
  const { locs: LOCS, sups: SUPS } = useCatalog(refreshKey)
  const [f, setF] = useState({ l: route.loc ?? '', t: route.sup ?? '', s: route.status ?? '' })
  const [searchText, setSearchText] = useState('')
  const [selKey, setSelKey] = useState<string | null>(null)
  const [allOnMobile, setAllOnMobile] = useState(false)
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'days_left', desc: false })
  const [flow, setFlow] = useState<FlowState | null>(null)

  useEffect(() => {
    setF({ l: route.loc ?? '', t: route.sup ?? '', s: route.status ?? '' })
  }, [route.loc, route.sup, route.status])

  function updateFilters(next: { l: string; t: string; s: string }) {
    setF(next)
    navigate(
      { view: 'inv', loc: next.l || undefined, sup: next.t || undefined, status: (next.s || undefined) as Status | undefined },
      { replace: true, preserveScroll: true }
    )
  }

  // All positions in one request; filters, counts and sorting then respond at once and always agree with each other.
  const inv = useApi<InvItem[]>('/api/inventory' + sq, refreshKey)
  const q = searchText.trim().toLowerCase()
  const scope = useMemo(
    () =>
      (inv.data ?? []).filter(
        (i) =>
          (!f.l || i.location === f.l) &&
          (!f.t || i.supply === f.t) &&
          (!q || `${i.location} ${i.supply} ${i.status}`.toLowerCase().includes(q))
      ),
    [inv.data, f.l, f.t, q]
  )
  const counts = countByStatus(scope)
  const rows = useMemo(() => sortInventory(f.s ? scope.filter((i) => i.status === f.s) : scope, sort.key, sort.desc), [scope, f.s, sort])
  const cur = rows.find((i) => i.location + i.supply === selKey) ?? rows[0]
  const filtered = Boolean(f.l || f.t || f.s || q)
  const clearFilters = () => {
    setSearchText('')
    updateFilters({ l: '', t: '', s: '' })
  }
  const proj = useApi<Proj>(
    cur
      ? '/api/inventory/projection' + (sq ? sq + '&' : '?') + new URLSearchParams({ location: cur.location, supply: cur.supply }).toString()
      : null,
    refreshKey
  )
  const events = useApi<IotEvent[]>('/api/iot/events?limit=8', refreshKey)

  return (
    <div>
      <PageHeader title="Inventory" subtitle="What each base holds, how long it lasts, and which positions need resupply first." />

      <div className="panel px-3.5 py-2.5 mb-4 flex flex-wrap gap-x-4 gap-y-2.5 items-center" role="group" aria-label="Inventory filters">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Risk">
          {(
            [
              ['', 'All', scope.length],
              ['CRITICAL', 'Critical', counts.CRITICAL],
              ['WARNING', 'Warning', counts.WARNING],
              ['NORMAL', 'Normal', counts.NORMAL],
            ] as const
          ).map(([k, label, n]) => (
            <Btn
              key={k}
              active={f.s === k}
              aria-pressed={f.s === k}
              onClick={() => updateFilters({ ...f, s: k })}
              className="max-md:min-h-[44px]"
              data-testid={`risk-filter-${k || 'ALL'}`}
            >
              {label}
              {inv.data && (
                <>
                  {' '}
                  <span className="tabular-nums">{n}</span>
                </>
              )}
            </Btn>
          ))}
        </div>
        <label className="text-sm text-mu flex items-center gap-1.5">
          Base
          <select id="il" value={f.l} onChange={(e) => updateFilters({ ...f, l: e.target.value })}>
            <option value="">All</option>
            {LOCS.map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <label className="text-sm text-mu flex items-center gap-1.5">
          Supply
          <select id="it" value={f.t} onChange={(e) => updateFilters({ ...f, t: e.target.value })}>
            <option value="">All</option>
            {SUPS.map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
        </label>
        <SearchInput
          value={searchText}
          onChange={setSearchText}
          placeholder="Search (press /)"
          label="Search base, supply or risk"
          className="w-44"
        />
        {filtered && <Btn onClick={clearFilters}>Clear filters</Btn>}
        <span className="text-sm text-mu ml-auto tabular-nums" data-testid="item-count">
          {inv.data && `${rows.length} items`}
        </span>
      </div>

      <Async state={inv} what="inventory">
        {() => (
          <div className="grid gap-4 mb-4 lg:grid-cols-[minmax(0,1fr)_340px] items-start">
            <Panel
              title="Stock positions"
              meta={`Bar: days of stock on a ${COVER_SCALE}-day scale. Tick: resupply lead time. A bar that ends before the tick runs out before resupply arrives.`}
            >
              {!rows.length ? (
                <EmptyState
                  title="No positions match these filters"
                  action={filtered ? <Btn onClick={clearFilters}>Clear filters</Btn> : undefined}
                />
              ) : (
                <>
                  <div className="hidden md:block">
                    <DataTable
                      stickyFirstCol
                      compact
                      label="Inventory position"
                      head={COLUMNS.map(([key, label]) => {
                        const on = sort.key === key
                        return (
                          <button
                            key={key}
                            type="button"
                            aria-label={`Sort by ${label}${on ? (sort.desc ? ', now descending' : ', now ascending') : ''}`}
                            onClick={() => setSort({ key, desc: on ? !sort.desc : false })}
                            className={`bg-transparent border-0 p-0 min-h-[24px] min-w-[24px] cursor-pointer text-xs font-medium ${
                              on ? 'text-tx' : 'text-mu hover:text-tx'
                            }`}
                          >
                            {label} <span aria-hidden>{on ? (sort.desc ? '↓' : '↑') : ''}</span>
                          </button>
                        )
                      })}
                    >
                      {rows.map((i) => (
                        <tr
                          key={i.location + i.supply}
                          aria-current={cur === i ? 'true' : undefined}
                          className={`row ${cur === i ? 'sel' : ''}`}
                          {...act(() => setSelKey(i.location + i.supply))}
                        >
                          <td className="font-medium">{i.location}</td>
                          <td>{i.supply}</td>
                          <td>
                            <span className="grid grid-cols-[38px_72px] items-center gap-2">
                              <span className="tabular-nums text-right" title={i.days_left === null ? NO_STOCKOUT : undefined}>
                                {formatCover(i.days_left)}
                              </span>
                              <CoverBar i={i} />
                            </span>
                          </td>
                          <td className="tabular-nums text-right">{fx(i.stock)}</td>
                          <td className="tabular-nums text-right">{fx(i.safety_stock)}</td>
                          <td className="tabular-nums text-right">{fx(i.daily_use)}</td>
                          <td className="tabular-nums text-right">{i.shortage_14d > 0 ? fx(i.shortage_14d) : '—'}</td>
                          <td>
                            <StatusTag s={i.status} />
                          </td>
                        </tr>
                      ))}
                    </DataTable>
                  </div>
                  <div className="md:hidden space-y-2">
                    {(allOnMobile ? rows : rows.slice(0, 10)).map((i) => (
                      <button
                        key={i.location + i.supply}
                        type="button"
                        aria-pressed={cur === i}
                        onClick={() => {
                          setSelKey(i.location + i.supply)
                          document.getElementById('position-detail')?.scrollIntoView({ block: 'start' })
                        }}
                        className={`w-full text-left border rounded p-3 cursor-pointer ${
                          cur === i ? 'border-ac bg-ins' : 'border-ln bg-pn'
                        }`}
                      >
                        <span className="flex items-center justify-between gap-2 mb-2">
                          <span className="font-semibold text-base text-tx">
                            {i.supply} · {i.location}
                          </span>
                          <StatusTag s={i.status} />
                        </span>
                        <CoverBar i={i} />
                        <span className="block text-xs text-soft mt-2 tabular-nums">
                          {formatCover(i.days_left)} days left ·{' '}
                          {i.route_feasible !== false && i.lead_days !== null
                            ? `resupply takes ${i.lead_days.toFixed(1)} d`
                            : `no usable route${
                                i.theoretical_lead_days != null ? ` (theoretical ETA ${i.theoretical_lead_days.toFixed(1)} d)` : ''
                              }`}{' '}
                          · {fx(i.stock)} scenario units in stock
                        </span>
                      </button>
                    ))}
                    {rows.length > 10 && (
                      <Btn onClick={() => setAllOnMobile((v) => !v)} className="w-full min-h-[44px]">
                        {allOnMobile ? 'Show the first 10 only' : `Show all ${rows.length} positions`}
                      </Btn>
                    )}
                  </div>
                </>
              )}
            </Panel>

            {cur && (
              <div id="position-detail" className="scroll-mt-14 max-lg:order-first lg:sticky lg:top-14">
                <Panel title={`${cur.supply} at ${cur.location}`} action={<StatusTag s={cur.status} />}>
                  {(() => {
                    const unbounded = cur.days_left === null
                    const feasible = cur.route_feasible !== false && cur.lead_days !== null
                    const late = !unbounded && feasible && cur.days_left! < cur.lead_days!
                    const coverSentence = unbounded
                      ? `${NO_STOCKOUT} at the forecast demand.`
                      : `Stock is expected to last ${cur.days_left!.toFixed(1)} days, until ${utcDate(cur.stockout_date)}.`
                    const leadSentence = feasible
                      ? ` Resupply takes ${cur.lead_days!.toFixed(1)} days${late ? ', so it would arrive too late.' : '.'}`
                      : ` No usable route can resupply this base${
                          cur.theoretical_lead_days != null
                            ? ` (slowest closed or unserved corridor: ${cur.theoretical_lead_days.toFixed(1)} days in theory).`
                            : '.'
                        }`
                    return (
                      <p
                        className={`m-0 mb-3 text-base ${late || (!feasible && cur.status !== 'NORMAL') ? 'text-cr' : 'text-tx'}`}
                        data-testid="position-summary"
                      >
                        {coverSentence}
                        {leadSentence}
                      </p>
                    )
                  })()}
                  <Async state={proj} what="projection">
                    {(p) => (
                      <LineChartBox
                        xFormat={(x) => x}
                        height={180}
                        label={`Projected stock of ${cur.supply} at ${cur.location} over ${p.days.length} days against its safety stock`}
                        data={p.days.map((d, i) => ({ date: 'D+' + d, stock: p.projected_stock[i], safety: p.safety_stock })) as never}
                        lines={[
                          { key: 'stock', name: 'Projected stock', color: pal.accent },
                          { key: 'safety', name: 'Safety stock', color: pal.danger, dashed: true },
                        ]}
                      />
                    )}
                  </Async>
                  {statusReason(cur) && (
                    <p className="m-0 mt-3 text-sm text-soft" data-testid="stockout-range">
                      {statusReason(cur)} Earliest and latest assume that use stays at the top or the bottom of its forecast range every
                      day.
                    </p>
                  )}
                  <div className="mt-3">
                    <KV
                      rows={[
                        ...stockoutRows(cur),
                        ['In stock', `${fx(cur.stock)} scenario units`],
                        ['Safety stock', `${fx(cur.safety_stock)} scenario units${cur.below_safety ? ' (stock is below it)' : ''}`],
                        ['Use per day', `${fx(cur.daily_use)} scenario units`],
                        ['Short in 14 days', `${fx(cur.shortage_14d)} scenario units`],
                        ['Suggested resupply', `${fx(cur.replenish_qty)} scenario units`],
                      ]}
                    />
                  </div>
                  <div className="flex flex-wrap gap-2 mt-3">
                    <Btn onClick={() => go('fc', { loc: cur.location, sup: cur.supply })}>Open forecast</Btn>
                    <Btn onClick={() => go('gis', { loc: cur.location })}>Open routes</Btn>
                  </div>
                </Panel>
              </div>
            )}
          </div>
        )}
      </Async>

      <UnevenStockPanel />

      <RiskBasis refreshKey={refreshKey} />

      <GridHalf>
        <StockEntry refreshKey={refreshKey} onSaved={refresh} />
        <Card title="Latest stock events">
          <Async state={events} what="stock events">
            {(ev) => (
              <DataTable compact label="Latest stock events" head={['Time', 'Recorded by', 'Type', 'Place and supply', 'Stock']}>
                {ev.map((e) => (
                  <tr key={e.id}>
                    <td className="font-mono">{utcStamp(e.event_time)}</td>
                    <td>
                      {e.source === 'manual' ? (
                        e.recorded_by ?? 'A signed-in operator'
                      ) : (
                        <>
                          <span className="font-mono">{e.device_id}</span> (simulated)
                        </>
                      )}
                    </td>
                    <td>{e.event_type}</td>
                    <td>
                      {e.location_id} · {e.supply_id}
                    </td>
                    <td className="font-mono tabular-nums whitespace-nowrap">
                      {fx(e.stock_before)} → {fx(e.stock_after)}
                    </td>
                  </tr>
                ))}
                {!ev.length && (
                  <tr>
                    <td colSpan={5}>No stock events yet.</td>
                  </tr>
                )}
              </DataTable>
            )}
          </Async>
          <div className="text-xs text-mu mt-2">
            <Tag tone="wr">Exercise</Tag> Entered by an operator or made by the scanner simulator. No hardware is connected.
          </div>
        </Card>
      </GridHalf>

      {flow && <IotFlow state={flow} />}
      <IotControls onDone={refresh} onFlow={setFlow} locs={LOCS} sups={SUPS} />
    </div>
  )
}

/** Supplies that run short at one base while another holds more than its own resupply target. */
function UnevenStockPanel() {
  const { sq, refreshKey } = useApp()
  const plan = useApi<Allocation>('/api/allocation' + sq, refreshKey)
  if (plan.data && !plan.data.uneven_stock) return null // an older API release does not send it
  const at = (x: { location: string; quantity: number; days_left: number | null }) =>
    `${x.location}: ${fx(x.quantity)} (${formatCover(x.days_left)} d left)`
  return (
    <Panel
      title="Uneven stock between bases"
      meta="Supplies that are short at one base while another base has more than it needs to last until resupply."
    >
      <Async state={plan} what="stock balance">
        {(d) =>
          d.uneven_stock?.length ? (
            <div data-testid="uneven-stock">
              <DataTable compact label="Uneven stock between bases" head={['Supply', 'Short at', 'Spare at', 'Spare stock could cover']}>
                {d.uneven_stock.map((u) => (
                  <tr key={u.supply}>
                    <td>{u.supply}</td>
                    <td className="tabular-nums">
                      {u.short.map((x) => (
                        <div key={x.location}>{at(x)}</div>
                      ))}
                    </td>
                    <td className="tabular-nums">
                      {u.spare.map((x) => (
                        <div key={x.location}>{at(x)}</div>
                      ))}
                    </td>
                    <td className="tabular-nums whitespace-nowrap">
                      {fx(u.coverable)} of {fx(u.need)} ({u.coverable_pct}%)
                    </td>
                  </tr>
                ))}
              </DataTable>
              <p className="m-0 mt-2 text-sm text-soft">
                Quantities are in scenario units. The data has no roads between bases, so this is an option to examine. The transport plan
                does not use it.
              </p>
            </div>
          ) : (
            <p className="m-0 text-soft" data-testid="uneven-stock">
              No base has spare stock of a supply that another base is short of.
            </p>
          )
        }
      </Async>
    </Panel>
  )
}

interface Basis {
  method: string
  source: string
  horizon_days: number
  status_rules: Record<string, string>
  predicted_shortage: string
  limitations: string[]
  forecast_model: { model_id: string; family: string; fallback_reason: string | null }
  shortage_onset_model: {
    integrated_with_inventory_status: boolean
    reason: string
    required_inputs: Record<string, string>
    available_in_application: Record<string, boolean>
  }
}

function RiskBasis({ refreshKey }: { refreshKey?: number }) {
  const b = useApi<Basis>('/api/inventory/risk-basis', refreshKey)
  return (
    <details className="panel p-3.5 mb-3" data-testid="risk-basis">
      <summary className="cursor-pointer text-sm font-medium text-mu hover:text-tx select-none">
        How is this risk estimated? Source, horizon and limitations
      </summary>
      <Async state={b} what="risk method">
        {(x) => (
          <div className="mt-3 text-sm space-y-2 border-t border-ln pt-3">
            <p>
              <b>Method:</b> {x.method}. {x.source}
            </p>
            <p>
              <b>Forecast used:</b> <span className="font-mono text-act">{x.forecast_model.model_id}</span> (
              {x.forecast_model.family.replace('_', ' ')})
              {x.forecast_model.fallback_reason ? `. Why not the trained model: ${plainFallback(x.forecast_model.fallback_reason)}` : '.'}
            </p>
            <p>
              <b>Horizon:</b> {x.horizon_days} days. Predicted shortage = {x.predicted_shortage}.
            </p>
            <ul className="list-disc pl-5 space-y-0.5">
              {Object.entries(x.status_rules).map(([k, v]) => (
                <li key={k}>
                  <b>{k}:</b> {v}
                </li>
              ))}
            </ul>
            <div>
              <b>Limitations:</b>
              <ul className="list-disc pl-5 space-y-0.5">
                {x.limitations.map((l) => (
                  <li key={l}>{l}</li>
                ))}
              </ul>
            </div>
            <p data-testid="shortage-model-status">
              <b>Trained shortage-onset model:</b>{' '}
              {x.shortage_onset_model.integrated_with_inventory_status ? 'Used for status.' : 'Not used for these statuses.'}{' '}
              {x.shortage_onset_model.reason}
            </p>
          </div>
        )}
      </Async>
    </details>
  )
}
