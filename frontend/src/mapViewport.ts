/**
 * What the map must do when its container's size changes.
 *
 * Leaflet measures its container once, when it is created. A map created inside a hidden element (for example the
 * mobile dashboard preview, which is `display:none` until the user opens it) measures 0×0, so its tiles and markers are
 * placed for a zero-sized canvas. When the container later gets a real size the map has to re-measure (invalidateSize)
 * and, because the earlier fit was computed for 0×0, fit its bounds again.
 */
export type ViewportAction = 'none' | 'remeasure' | 'remeasure-and-fit'

export interface Size {
  width: number
  height: number
}

const isEmpty = (s: Size) => s.width <= 0 || s.height <= 0

export function viewportAction(prev: Size, next: Size): ViewportAction {
  if (isEmpty(next)) return 'none'
  if (isEmpty(prev)) return 'remeasure-and-fit'
  if (prev.width !== next.width || prev.height !== next.height) return 'remeasure'
  return 'none'
}
