export type Status = 'NORMAL' | 'WARNING' | 'CRITICAL'
export interface Scenario {
  demand: number
  weather: number
  road: number
  vehicles: number
  closed_routes?: string[]
  closed_depots?: string[]
  delay_days?: number
}
export const BASELINE: Scenario = { demand: 0, weather: 0, road: 0, vehicles: 1 }

export interface Health {
  status: 'ok' | 'degraded'
  api: string
  data_notice: string
  simulated_iot: boolean
  scenario_now?: string // the scenario's fixed clock; absent on older API releases
  database: { connected: boolean; postgis?: string; counts?: Record<string, number>; error?: string }
  components?: Record<string, { status: string; family?: string }>
  build?: { git_sha: string; api_version: string }
}
export interface Loc {
  id: string
  name: string
  kind: 'DEPOT' | 'FORWARD'
  lat: number
  lon: number
  status: Status | null
  n_critical: number
  n_warning: number
  n_normal: number
  min_days: number | null
  min_supply: string | null
  short_units: number
  demand_per_day: number
  best_route: string | null
  best_route_risk: number | null
  available_capacity: number | null
}
export interface Terrain {
  type: string
  difficulty: number
  elevation_band: number
  elevation_label: string
  risk: number
  elevation_range_m?: [number, number] | null
}
export interface Route {
  id: string
  depot: string
  destination: string
  distance_km: number
  geo_length_km: number | null
  road_condition: number
  road_label: string
  terrain: Terrain
  nominal_speed_kmh: number
  effective_speed_kmh: number
  eta_h: number
  delay_h: number
  weather_risk: number
  weather_level: string
  risk: number
  risk_level: string
  vehicle_capacity: number
  feasible: boolean
  blocked_reason?: string
  coordinates: [number, number][]
  combined_score?: number
  decision?: string
}
export interface InvItem {
  location: string
  supply: string
  stock: number
  safety_stock: number
  daily_use: number
  days_left: number | null
  shortage_14d: number
  status: Status
  lead_days: number | null
  theoretical_lead_days?: number | null
  route_feasible?: boolean
  stockout_date: string | null
  replenish_qty: number
  below_safety: boolean
  days_earliest?: number | null
  days_latest?: number | null
  stockout_earliest?: string | null
  stockout_latest?: string | null
  status_basis?: 'expected_date' | 'safety_stock' | null
}
export interface Insight {
  location: string
  supply: string
  days_cover: number | null
  status: Status
  headline: string
  predicted_demand_14d: number
  stock: number
  safety_stock: number
  stockout_date: string | null
  lead_days: number | null
  theoretical_lead_days?: number | null
  route_feasible?: boolean
  replenish_qty: number
  source: string | null
  vehicle: string | null
  route: string | null
  reason: string
  allocated?: number
  unmet?: number
  legs?: { vehicle: string; route: string; depot: string; quantity: number }[] // the dispatch plan's row; absent on older API releases
}
export interface Why {
  location: string
  status: Status
  weather_index: number
  best_route: string | null
  best_route_risk_level: string | null
  best_route_risk: number | null
  summary: string
  items: {
    supply: string
    demand_change_pct: number
    stock: number
    days_cover: number | null
    safety: number
    below_safety: boolean
    lead_days: number | null
    theoretical_lead_days?: number | null
    route_feasible?: boolean
  }[]
}
export interface Vehicle {
  id: string
  depot_id: string
  vehicle_type: string
  capacity: number
  effective_capacity: number
  available: boolean
  route?: string | null
  loaded?: number
  used_pct?: number | null
}
export interface UnevenStock {
  supply: string
  need: number
  spare_total: number
  coverable: number
  coverable_pct: number
  short: { location: string; status: Status; quantity: number; days_left: number | null }[]
  spare: { location: string; quantity: number; days_left: number | null }[]
}
export interface Priority {
  rank: number
  location: string
  supply: string
  status: Status
  score: number
  components: Record<string, number>
  days_cover: number | null
  stockout_date: string | null
  replenish_qty: number
  best_route: string | null
  route_feasible: boolean
}
export interface AllocRow {
  rank: number
  location: string
  supply: string
  score: number
  safety_deficit: number
  lead_days: number | null
  theoretical_lead_days?: number | null
  route_feasible?: boolean
  need: number
  allocated: number
  unmet: number
  minimum_need?: number
  minimum_unmet?: number
  status: string
  unmet_reason: string
  legs: { vehicle: string; route: string; depot: string; quantity: number }[]
}
/** Optional plan fields (`minimum_*`, `by_supply`, `critical_below_minimum`) are absent on older API releases.
 *  Quantities of one supply; `items` counts the needs (one per base) and how many the plan covers fully or partly. */
export interface SupplyPlan {
  supply: string
  need: number
  allocated: number
  unmet: number
  items: number
  items_full: number
  items_partial: number
}
export interface BelowMinimum {
  location: string
  supply: string
  minimum_need: number
  allocated: number
  minimum_unmet: number
  unmet_reason: string
}
export interface Allocation {
  label: string
  total_need: number
  fleet_capacity: number
  allocated: number
  unmet: number
  capacity_left: number
  pooled_fleet_deficit: number
  by_supply?: SupplyPlan[]
  critical_below_minimum?: BelowMinimum[]
  uneven_stock?: UnevenStock[]
  vehicle_use?: { vehicle: string; depot: string; route: string | null; capacity: number; loaded: number; used_pct: number | null }[]
  unmet_by_reason: Record<string, number>
  rows: AllocRow[]
  notes: string[]
  depot_stock_used: { depot: string; supply: string; start: number; remaining: number; used: number }[]
}
export interface Dashboard {
  kpis: Record<string, number | string>
  scenario_active: boolean
  scenario: Scenario
  forecast_chart: { date: string; actual: number | null; forecast: number | null }[]
  system_status: { engine: string; ok: boolean; detail: string }[]
  data_coverage: Record<string, number>
  pipeline: { stage: string; detail: string }[]
}
export interface DecisionItem {
  rank: number
  location: string
  supply: string
  status: Status
  score: number
  days_cover: number | null
  stockout_date: string | null
  need: number
  allocated: number
  unmet: number
  unmet_reason: string
  minimum_need?: number
  minimum_unmet?: number
  legs: { vehicle: string; route: string; depot: string; quantity: number }[]
  depot: string | null
  route_id: string | null
  eta_h: number | null
  route_risk: number | null
  route_risk_level: string | null
  headline: string
  reason: string
  components: Record<string, number>
}
export interface TransportSummary {
  available_units: number
  committed_units: number
  short_units: number
  total_need_units: number
  unmet_units: number
  capacity_left_units: number
  by_supply?: SupplyPlan[]
  critical_below_minimum?: BelowMinimum[]
}
export interface DashboardSummary {
  kpis: Record<string, number | string>
  scenario: Scenario
  scenario_active: boolean
  freshness: {
    history_through: string | null
    last_inventory_event_at: string | null
    forecasts_generated_at: string | null
    models: Record<string, number>
    scenario_now?: string
  }
  model: { id: string; family: string; fallback_reason: string | null }
  decisions: DecisionItem[]
  locations: Loc[]
  routes: Route[]
  inventory_matrix: InvItem[]
  vehicles: Vehicle[]
  transport: TransportSummary
  recent_events: IotEvent[]
}
export interface Container {
  container_id: string
  source: string
  destination: string
  supply: string
  quantity: number
  status: string
  last_update_sim: string
  route: string
  vehicle: string
}
export interface IotEvent {
  id: number
  event_time: string
  device_id: string
  tag_id: string
  event_type: string
  location_id: string
  supply_id: string
  quantity: number
  stock_before: number
  stock_after: number
  simulated: boolean
  clipped_at_zero: boolean
  source?: 'manual' | 'scanner'
  recorded_by?: string | null
}
export interface SimResult {
  params: Scenario
  run_id: number | null
  before: Record<string, number>
  after: Record<string, number>
  locations: { id: string; before: Status; after: Status; days_before: number | null; days_after: number | null }[]
  routes: { id: string; eta_before: number; eta_after: number; risk_before: number; risk_after: number; blocked_reason?: string }[]
  explanation: string[]
  smaller_deliveries?: { location: string; supply: string; before: number; after: number }[]
}
