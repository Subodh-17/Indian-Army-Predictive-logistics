import { useApi } from '../api'
import type { Route } from '../types'
import { Async, Card, DataTable, LevelTag } from './ui'

interface Day {
  date: string
  rain_mm: number
  gust_kmh: number
  index: number
}
interface Live {
  fetched_at: string
  routes: { route: string; days: Day[]; index: number; level: string; eta_h: number }[]
}

const day = (d: string) => new Date(d + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })

/** The real forecast for the next days along each route, next to the plan. It never changes the plan, which belongs to the scenario's own date. */
export default function LiveWeather({ routes }: { routes: Route[] }) {
  const live = useApi<Live>('/api/routes/live-weather')
  if (live.error?.status === 404) return null // an older server release without this address
  return (
    <Card title="Real weather on the routes now" meta="For information: the plan does not use it" className="mt-4">
      <Async state={live} what="live weather">
        {(w) => (
          <div data-testid="live-weather">
            <DataTable
              compact
              stickyFirstCol
              label="Real weather forecast per route"
              head={['Route', ...(w.routes[0]?.days ?? []).map((d) => day(d.date)), 'Weather', 'Travel time in it', 'In the plan']}
            >
              {w.routes.map((r) => (
                <tr key={r.route}>
                  <td className="font-mono font-semibold">{r.route}</td>
                  {r.days.map((d) => (
                    <td key={d.date} className="tabular-nums">
                      {d.rain_mm.toFixed(1)} mm, gusts {Math.round(d.gust_kmh)} km/h
                    </td>
                  ))}
                  <td>
                    <LevelTag level={r.level} />
                  </td>
                  <td className="font-mono tabular-nums">{r.eta_h.toFixed(1)} h</td>
                  <td className="font-mono tabular-nums">{routes.find((x) => x.id === r.route)?.eta_h.toFixed(1) ?? '—'} h</td>
                </tr>
              ))}
            </DataTable>
            <p className="m-0 mt-2 text-xs text-mu">
              The worst value at the start, the middle and the end of each route, asked{' '}
              {new Date(w.fetched_at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })}.{' '}
              <a className="underline" href="https://open-meteo.com/" target="_blank" rel="noreferrer">
                Weather data by Open-Meteo.com
              </a>
            </p>
          </div>
        )}
      </Async>
    </Card>
  )
}
