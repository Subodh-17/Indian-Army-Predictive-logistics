import { formatCover, statusGlyph } from '../format'
import type { InvItem } from '../types'
import { Btn, Panel } from './ui'

function heatCellClass(status: string): string {
  if (status === 'CRITICAL') return 'bg-cr/15 text-cr border-cr/40'
  if (status === 'WARNING') return 'bg-wr/15 text-wr border-wr/40'
  return 'bg-transparent text-soft border-ln'
}

export default function RiskMatrix({
  locs,
  sups,
  lookup,
  onOpenInventory,
  onOpenForecast,
}: {
  locs: string[]
  sups: string[]
  lookup: Map<string, InvItem>
  onOpenInventory: (loc?: string) => void
  onOpenForecast: (loc: string, sup: string) => void
}) {
  return (
    <Panel
      title="Days of stock left, by base and supply"
      meta="! critical, ▲ warning. Select a cell to open its forecast."
      action={<Btn onClick={() => onOpenInventory()}>Open inventory</Btn>}
    >
      {/* Tablet + Desktop compact heat matrix */}
      <div className="hidden md:block" data-testid="risk-matrix">
        <div className="overflow-x-auto border border-ln rounded bg-bg/40">
          <table className="compact border-collapse w-full">
            <thead>
              <tr>
                <th className="sticky left-0 z-10 bg-ins">Location</th>
                {sups.map((s) => (
                  <th key={s} className="text-center whitespace-nowrap">
                    {s}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {locs.map((loc) => (
                <tr key={loc}>
                  <td className="sticky left-0 z-10 bg-pn border-r border-ln font-mono font-semibold whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => onOpenInventory(loc)}
                      className="text-tx hover:text-act underline decoration-ln bg-transparent border-0 p-0 min-h-[24px] font-mono text-sm cursor-pointer"
                    >
                      {loc}
                    </button>
                  </td>
                  {sups.map((sup) => {
                    const cell = lookup.get(`${loc}|${sup}`)
                    if (!cell)
                      return (
                        <td key={sup} className="text-center text-mu">
                          —
                        </td>
                      )
                    return (
                      <td key={sup} className="p-1 text-center">
                        <button
                          type="button"
                          onClick={() => onOpenForecast(loc, sup)}
                          title={`${loc} · ${sup}: ${formatCover(cell.days_left)} d cover (${cell.status})`}
                          className={`w-full px-1.5 py-1 rounded border text-sm font-medium tabular-nums cursor-pointer transition-colors hover:border-ac ${heatCellClass(
                            cell.status
                          )}`}
                        >
                          {formatCover(cell.days_left)} d{cell.status !== 'NORMAL' && ` ${statusGlyph(cell.status)}`}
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
        {locs.map((loc) => {
          const rowItems = sups
            .map((sup) => lookup.get(`${loc}|${sup}`))
            .filter((x): x is InvItem => Boolean(x))
            .sort((a, b) => (a.days_left ?? Infinity) - (b.days_left ?? Infinity))
          const flagged = rowItems.filter((x) => x.status !== 'NORMAL').slice(0, 4)
          return (
            <div key={loc} className="border border-ln rounded p-2.5 bg-ins/60 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono font-semibold text-base text-tx">{loc}</span>
                <Btn onClick={() => onOpenInventory(loc)}>Inventory →</Btn>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(flagged.length ? flagged : rowItems.slice(0, 3)).map((cell) => (
                  <button
                    key={cell.supply}
                    type="button"
                    onClick={() => onOpenForecast(loc, cell.supply)}
                    className={`min-h-[44px] px-2.5 py-1 rounded border text-sm tabular-nums cursor-pointer ${heatCellClass(cell.status)}`}
                  >
                    {cell.status !== 'NORMAL' && `${statusGlyph(cell.status)} `}
                    {cell.supply} {formatCover(cell.days_left)} d
                  </button>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </Panel>
  )
}
