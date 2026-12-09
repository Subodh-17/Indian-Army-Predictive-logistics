/**
 * Vehicle-availability control for the what-if simulation (audit finding F-15).
 * The slider position IS the availability in percent: moving right increases availability, matching the readout.
 * The API accepts vehicles in [0.5, 1.0] (see backend routers/common.py `scenario`).
 */
export const VEHICLE_SLIDER = { min: 50, max: 100 } as const

export const vehiclesToSlider = (vehicles: number): number =>
  Math.min(VEHICLE_SLIDER.max, Math.max(VEHICLE_SLIDER.min, Math.round(vehicles * 100)))

export const sliderToVehicles = (position: number): number =>
  Math.min(VEHICLE_SLIDER.max, Math.max(VEHICLE_SLIDER.min, Math.round(position))) / 100
