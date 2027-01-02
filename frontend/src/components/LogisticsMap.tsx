import { Fragment, useCallback, useEffect, useState } from 'react'
import { MapContainer, Marker, Polyline, Popup, TileLayer, Tooltip, useMap } from 'react-leaflet'
import L from 'leaflet'
import type { Loc, Route } from '../types'
import { blockedText, fx, riskLevel, statusGlyph } from '../format'
import { useApp } from '../state'
import { usePalette, type Palette } from '../theme'
import { viewportAction } from '../mapViewport'

const TILE_URL = import.meta.env.VITE_TILE_URL || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const TILE_ATTRIBUTION =
  import.meta.env.VITE_TILE_ATTRIBUTION ||
  '\u00a9 <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors \u00b7 fictional overlay'

const depotIcon = L.divIcon({ className: '', html: '<div class="depot-icon"></div>', iconSize: [16, 16], iconAnchor: [8, 8] })
export interface MapFocus {
  selected: string | null
  alternatives: string[]
  source?: string
  dest?: string
}

function along(coords: [number, number][], frac: number) {
  const k = Math.cos((coords[0][0] * Math.PI) / 180)
  const seg = coords.slice(1).map((c, i) => ({ a: coords[i], b: c, len: Math.hypot((c[1] - coords[i][1]) * k, c[0] - coords[i][0]) }))
  let want = seg.reduce((t, x) => t + x.len, 0) * frac
  for (const x of seg) {
    if (want <= x.len || x === seg[seg.length - 1]) {
      const t = x.len ? Math.min(1, want / x.len) : 0
      return {
        pos: [x.a[0] + (x.b[0] - x.a[0]) * t, x.a[1] + (x.b[1] - x.a[1]) * t] as [number, number],
        angle: -(Math.atan2(x.b[0] - x.a[0], (x.b[1] - x.a[1]) * k) * 180) / Math.PI,
      }
    }
    want -= x.len
  }
  return { pos: coords[0], angle: 0 }
}

const LABEL_FRACS = [0.24, 0.76, 0.35, 0.65]
function labelAlong(coords: [number, number][], locs: Loc[]) {
  if (!locs.length) return along(coords, 0.28)
  let best = along(coords, LABEL_FRACS[0])
  let bestDist = -1
  for (const f of LABEL_FRACS) {
    const p = along(coords, f)
    const minDist = Math.min(...locs.map((l) => Math.hypot(p.pos[0] - l.lat, p.pos[1] - l.lon)))
    if (minDist > bestDist) {
      bestDist = minDist
      best = p
    }
  }
  return best
}

const arrowIcon = (color: string, angle: number, big: boolean) => {
  const el = document.createElement('div')
  el.className = 'route-arrow'
  el.style.color = color
  el.style.transform = `rotate(${angle}deg)`
  el.style.fontSize = `${big ? 18 : 13}px`
  el.textContent = '▶'
  return L.divIcon({ className: '', iconSize: [18, 18], iconAnchor: [9, 9], html: el })
}

const labelIcon = (text: string, color: string, width = 165) => {
  const el = document.createElement('div')
  el.className = 'route-label'
  el.style.color = color
  el.style.display = 'inline-block'
  el.textContent = text
  return L.divIcon({ className: '', iconSize: [width, 20], iconAnchor: [width / 2, 10], html: el })
}

const forwardIcon = (glyph: string, fillColor: string, selected: boolean) => {
  const el = document.createElement('div')
  el.className = `loc-glyph ${selected ? 'loc-glyph-sel' : ''}`
  el.style.backgroundColor = fillColor
  el.textContent = glyph
  return L.divIcon({ className: '', iconSize: selected ? [26, 26] : [22, 22], iconAnchor: selected ? [13, 13] : [11, 11], html: el })
}

const ELEV_COLOR = ['#27413a', '#3d5a3f', '#6b6a3a', '#8a5a3a']
const palStatusColor = (pal: Palette, status: string | null) =>
  status === 'CRITICAL' ? pal.danger : status === 'WARNING' ? pal.warn : pal.ok
const palRiskColor = (pal: Palette, risk: number) => (risk < 0.3 ? pal.ok : risk < 0.5 ? pal.warn : pal.danger)

function ViewportController({ locs, resetNonce }: { locs: Loc[]; resetNonce: number }) {
  const map = useMap()
  const fit = useCallback(() => {
    if (locs.length) map.fitBounds(L.latLngBounds(locs.map((l) => [l.lat, l.lon] as [number, number])).pad(0.18), { animate: false })
  }, [locs, map])

  useEffect(() => {
    fit()
    const t = window.setTimeout(() => {
      if (map.getContainer().isConnected) map.invalidateSize({ animate: false })
    }, 60)
    return () => window.clearTimeout(t)
  }, [fit, resetNonce, map])

  // Re-measure when the container is resized, and re-fit when it goes from hidden (0×0) to visible: Leaflet does not
  // notice an element becoming visible, only window resizes.
  useEffect(() => {
    const el = map.getContainer()
    if (typeof ResizeObserver === 'undefined') return
    let prev = { width: el.clientWidth, height: el.clientHeight }
    const ro = new ResizeObserver(() => {
      const next = { width: el.clientWidth, height: el.clientHeight }
      const action = viewportAction(prev, next)
      prev = next
      if (action === 'none') return
      map.invalidateSize({ animate: false })
      if (action === 'remeasure-and-fit') fit()
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [map, fit])
  return null
}

/** Interactive scenario map: color + glyph markers, explicit route focus, off-by-default terrain layer, Reset view, and fictional overlay watermark (spec §5). */
export default function LogisticsMap({
  locs,
  routes,
  height = 460,
  focus,
  selectedLocId,
  onSelectLoc,
  onSelectRoute,
}: {
  locs: Loc[]
  routes: Route[]
  height?: number
  focus?: MapFocus
  selectedLocId?: string | null
  onSelectLoc?: (id: string) => void
  onSelectRoute?: (id: string) => void
}) {
  const { sel, pick } = useApp()
  const pal = usePalette()
  const [tilesFailed, setTilesFailed] = useState(0)
  const [terrain, setTerrain] = useState(false)
  const [layersOpen, setLayersOpen] = useState(false)
  const [resetNonce, setResetNonce] = useState(0)
  const failed = tilesFailed >= 3

  const selectLoc = (id: string) => (onSelectLoc ? onSelectLoc(id) : pick('loc', id))
  const selectRoute = (id: string) => (onSelectRoute ? onSelectRoute(id) : pick('rt', id))

  return (
    <div>
      {failed && (
        <div role="status" className="mb-2 text-xs text-wr border border-wr/60 bg-warnbg px-2.5 py-1.5 rounded">
          Map tiles unavailable (offline, blocked, or provider not configured) — fictional positions still shown on a plain canvas.
        </div>
      )}
      <div className="relative border border-ln rounded overflow-hidden" style={{ height }} data-testid="leaflet-map">
        <MapContainer center={[22.3, 79.0]} zoom={9} style={{ height: '100%', width: '100%' }} scrollWheelZoom>
          <TileLayer
            attribution={TILE_ATTRIBUTION}
            url={TILE_URL}
            eventHandlers={{ tileerror: () => setTilesFailed((n) => n + 1), tileload: () => setTilesFailed(0) }}
          />
          <ViewportController locs={locs} resetNonce={resetNonce} />

          {terrain &&
            routes.map((r) => (
              <Polyline
                key={'t' + r.id}
                positions={r.coordinates}
                pathOptions={{
                  color: ELEV_COLOR[r.terrain.elevation_band],
                  weight: 14 + r.terrain.difficulty * 12,
                  opacity: 0.45,
                  lineCap: 'round',
                }}
              >
                <Tooltip sticky>
                  {r.terrain.type} · {r.terrain.elevation_label} · terrain risk {Math.round(r.terrain.risk * 100)}
                </Tooltip>
              </Polyline>
            ))}

          {routes.map((r) => {
            const on = sel.kind === 'rt' && sel.id === r.id
            const shut = blockedText(r) // never dimmed, and never drawn as selected or as an alternative
            const isSel = !shut && !!focus && focus.selected === r.id
            const isAlt = !shut && !!focus && focus.alternatives.includes(r.id)
            const dim = !shut && !!focus && !isSel && !isAlt
            const col = shut ? pal.danger : isSel ? pal.info : isAlt ? pal.mu : palRiskColor(pal, r.risk)
            const mid = along(r.coordinates, 0.62)
            const lab = isSel ? labelAlong(r.coordinates, locs) : mid
            return (
              <Fragment key={r.id}>
                <Polyline
                  positions={r.coordinates}
                  eventHandlers={{ click: () => selectRoute(r.id) }}
                  pathOptions={{
                    color: col,
                    weight: shut ? 5 : isSel ? 4 : isAlt ? 2 : on ? 4 : 3,
                    dashArray: shut ? '1 9' : isAlt ? '5 6' : r.road_condition > 0.4 && !isSel ? '7 6' : undefined,
                    opacity: dim ? 0.3 : 0.95,
                  }}
                >
                  <Popup>
                    <b>
                      {r.id} · {r.depot} → {r.destination}
                    </b>
                    {shut ? ` · ${shut.toUpperCase()}` : isSel ? ' · SELECTED' : isAlt ? ' · alternative' : ''}
                    <br />
                    {r.distance_km} km · ETA {r.eta_h.toFixed(1)} h (+{r.delay_h.toFixed(1)} h)
                    <br />
                    Road {r.road_label} · weather {r.weather_level} · risk{' '}
                    <b style={{ color: col }}>
                      {riskLevel(r.risk)} ({Math.round(r.risk * 100)})
                    </b>
                    <br />
                    {r.terrain.type} · {r.terrain.elevation_label} · capacity {fx(r.vehicle_capacity)} scenario units
                  </Popup>
                  <Tooltip sticky>
                    {r.id} · {shut ?? `risk ${Math.round(r.risk * 100)} · ${r.eta_h.toFixed(1)} h`}
                  </Tooltip>
                </Polyline>
                {!dim && !shut && (
                  <Marker
                    position={mid.pos}
                    icon={arrowIcon(col, mid.angle, isSel)}
                    interactive={false}
                    keyboard={false}
                    zIndexOffset={400}
                  />
                )}
                {(isSel || shut) && (
                  <Marker
                    position={lab.pos}
                    icon={
                      shut
                        ? labelIcon(`✕ ${r.id}`, col, 52)
                        : labelIcon(`${r.id} · risk ${Math.round(r.risk * 100)} · ${r.eta_h.toFixed(1)} h`, col)
                    }
                    interactive={false}
                    keyboard={false}
                    zIndexOffset={500}
                  />
                )}
              </Fragment>
            )
          })}

          {locs
            .filter((l) => l.kind === 'DEPOT')
            .map((l) => (
              <Marker key={l.id} position={[l.lat, l.lon]} icon={depotIcon} title={`${l.name} (depot)`} alt={`${l.name} (depot)`}>
                <Tooltip permanent direction="bottom" offset={[0, 8]}>
                  {l.id}
                  {focus?.source === l.id ? ' · Source' : ''}
                </Tooltip>
                <Popup>
                  <b>{l.name}</b>
                  <br />
                  Depot · available capacity {fx(l.available_capacity)} scenario units
                </Popup>
              </Marker>
            ))}

          {locs
            .filter((l) => l.kind === 'FORWARD')
            .map((l) => {
              const on = (selectedLocId ?? (sel.kind === 'loc' ? sel.id : null)) === l.id
              const fill = palStatusColor(pal, l.status)
              const glyph = statusGlyph(l.status)
              return (
                <Marker
                  key={l.id}
                  position={[l.lat, l.lon]}
                  icon={forwardIcon(glyph, fill, on)}
                  title={`${l.name} · ${l.status ?? 'UNKNOWN'} (${glyph})`}
                  alt={`${l.name} (${l.status ?? 'UNKNOWN'})`}
                  eventHandlers={{ click: () => selectLoc(l.id) }}
                  zIndexOffset={on ? 700 : 600}
                >
                  <Tooltip direction="top" offset={[0, -10]}>
                    {l.id} ({glyph}) · min cover {l.min_days !== null ? `${l.min_days.toFixed(1)} d` : '—'}
                    {l.best_route ? '' : ' · cut off'}
                  </Tooltip>
                  <Popup>
                    <b>{l.name}</b> · <b style={{ color: fill }}>{l.status}</b>
                    <br />
                    Inventory: {l.n_critical} critical · {l.n_warning} warning · {l.n_normal} normal
                    <br />
                    Min cover {l.min_days?.toFixed(1)} d ({l.min_supply})<br />
                    {l.best_route && l.best_route_risk !== null
                      ? `Best route ${l.best_route} (risk ${Math.round(l.best_route_risk * 100)})`
                      : 'Cut off: no usable route'}
                  </Popup>
                </Marker>
              )
            })}
        </MapContainer>

        {/* Map corner controls: Layer toggle + Reset view (inside map container, clean non-floating chrome) */}
        <div className="absolute top-2.5 right-2.5 z-[500] flex flex-col items-end gap-1.5">
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={() => setResetNonce((n) => n + 1)}
              className="px-2.5 py-1 min-h-[32px] text-xs font-medium bg-pn/95 text-tx border border-ln rounded hover:bg-hov cursor-pointer"
            >
              Reset view
            </button>
            <button
              type="button"
              aria-expanded={layersOpen}
              onClick={() => setLayersOpen((v) => !v)}
              className="px-2.5 py-1 min-h-[32px] text-xs font-medium bg-pn/95 text-tx border border-ln rounded hover:bg-hov cursor-pointer"
            >
              Layers ▾
            </button>
          </div>
          {layersOpen && (
            <div className="panel p-2.5 text-xs bg-pn/95">
              <label className="flex items-center gap-2 cursor-pointer text-tx">
                <input type="checkbox" checked={terrain} onChange={(e) => setTerrain(e.target.checked)} />
                <span>Terrain &amp; elevation band</span>
              </label>
            </div>
          )}
        </div>

        {/* Persistent fictional overlay watermark (spec §5.1 / F-11) */}
        <div
          data-testid="map-watermark"
          className="absolute bottom-7 left-2.5 z-[450] pointer-events-none bg-pn/90 border border-ln px-2 py-0.5 sm:px-2.5 sm:py-1 rounded text-xs text-soft"
        >
          Fictional positions
        </div>
      </div>

      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-mu mt-2">
        <span>
          <b className="text-ok">✓</b> Normal
        </span>
        <span>
          <b className="text-wr">▲</b> Warning
        </span>
        <span>
          <b className="text-cr">!</b> Critical
        </span>
        <span>
          <span className="inline-block w-2.5 h-2.5 bg-ac align-middle mr-1 rounded-xs" />
          Depot
        </span>
        <span>
          <span className="inline-block w-5 border-t-2 border-info align-middle mr-1.5" />
          Selected route
        </span>
        <span>
          <span className="inline-block w-5 border-t-2 border-dashed border-mu align-middle mr-1.5" />
          Alternative
        </span>
        <span>
          <span className="inline-block w-5 border-t-2 border-dotted border-cr align-middle mr-1.5" />
          Route that cannot be used
        </span>
      </div>
    </div>
  )
}
