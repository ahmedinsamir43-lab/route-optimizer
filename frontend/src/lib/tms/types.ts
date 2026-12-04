/** Antworttypen der TMS-Schnittstellen (/api/tms/*), Spiegel der Backend-Darstellung. */

export type LiveState = "planned" | "on_time" | "en_route" | "risk" | "critical" | "no_signal";
export type Severity = "info" | "warning" | "critical";
export type KpiStatus = "good" | "warning" | "critical" | "neutral";

export interface LatLng {
  lat: number;
  lng: number;
}

export interface Meta {
  source: "demo" | "production";
  simulated: boolean;
  day: string;
  now: string;
  clock: { running: boolean; speed: number };
  generated_at: string;
  routing: string;
}

export interface Kpi {
  id: string;
  value: number | null;
  unit: "count" | "percent" | "eur" | "eur_per_km" | "km";
  status: KpiStatus;
  delta: { absolute: number; relative: number | null } | null;
  higher_is_better: boolean | null;
  target: number | null;
  plan: number | null;
  sparkline: (number | null)[];
  context: Record<string, unknown>;
}

export interface TourStopView {
  sequence: number;
  kind: "depot_start" | "delivery" | "depot_end";
  order_id: string | null;
  order_number: string | null;
  customer: string | null;
  name: string;
  address: string | null;
  city: string;
  lat: number;
  lng: number;
  planned_arrival: string;
  arrival: string | null;
  departure: string | null;
  window_start: string | null;
  window_end: string | null;
  state: "done" | "current" | "open" | "blocked";
  delay_minutes: number;
  window_state: "ok" | "risk" | "late" | null;
  service_minutes: number;
}

export interface CostBreakdown {
  fuel_eur: number;
  labor_eur: number;
  toll_eur: number;
  vehicle_eur: number;
  total_eur: number;
}

export interface TourRow {
  id: string;
  number: string;
  version: number;
  status: string;
  state: LiveState;
  depot: { id: string; name: string; city: string };
  driver: { id: string; name: string } | null;
  vehicle: { id: string; plate: string; type: string } | null;
  start: { city: string; name: string };
  end: { city: string; name: string };
  planned_start: string;
  planned_end: string;
  eta_end: string | null;
  progress: number;
  distance_km: number;
  driven_km: number;
  drive_minutes: number;
  planned_cost: number;
  estimated_cost: number;
  cost_breakdown: CostBreakdown;
  revenue: number;
  utilization: number;
  remaining_drive_day_minutes: number;
  remaining_drive_block_minutes: number;
  delay_minutes: number;
  window_status: "ok" | "risk" | "late";
  window_violations: number;
  stops_total: number;
  stops_done: number;
  next_stop: { city: string; name: string; eta: string | null } | null;
  activity: string;
  position: LatLng;
  last_update: string | null;
  gps_ok: boolean;
  events: string[];
  planned_path: LatLng[];
  traveled_path: LatLng[];
  stops: TourStopView[];
  reference_distance_km: number;
  reference_cost: number;
  simulated: boolean;
}

export interface TourDetail extends TourRow {
  planned_cost_breakdown: CostBreakdown;
  reference_cost_breakdown: CostBreakdown;
  reference_drive_minutes: number;
  service_minutes: number;
  load: { weight_kg: number; pallets: number; volume_m3: number };
  breaks: { after_sequence: number; start: string; minutes: number }[];
  driven_minutes: number;
  optimizer: string;
  optimization_mode: string;
  history: { at: string; status: string; note: string | null }[];
  scenario: string;
}

export interface VehicleRow {
  id: string;
  plate: string;
  type: string;
  type_code: string;
  depot_id: string;
  availability: "available" | "in_use" | "maintenance" | "breakdown";
  state: LiveState | "idle";
  position: LatLng;
  driver_id: string | null;
  tour_id: string | null;
  last_update: string | null;
  odometer_km: number;
  maintenance_status: string;
  payload_kg: number;
  pallets: number;
  volume_m3: number;
  telematics: string;
}

export interface DriverRow {
  id: string;
  name: string;
  depot_id: string;
  status: string;
  absence_reason: string | null;
  license_classes: string[];
  vehicle_id: string | null;
  tour_id: string | null;
  tour_number: string | null;
  tour_phase: string | null;
  state: LiveState | null;
  progress: number | null;
  eta_end: string | null;
  position: LatLng | null;
  place: string | null;
  last_update: string | null;
  connection: "online" | "offline" | "none";
  remaining_drive_day_minutes: number;
  remaining_drive_block_minutes: number;
  driven_minutes: number;
  drive_time_source: "estimated" | "tachograph";
  completed_tours_30d: number;
  simulated: boolean;
}

export interface Recommendation {
  action: string;
  label: string;
  reason: string;
}

export interface Notification {
  id: string;
  kind: string;
  severity: Severity;
  title: string;
  message: string;
  at: string;
  tour_id: string | null;
  vehicle_id: string | null;
  driver_id: string | null;
  order_id: string | null;
  recommendations: Recommendation[];
  simulated: boolean;
}

export interface Depot {
  id: string;
  name: string;
  lat: number;
  lng: number;
}

export interface Overview {
  meta: Meta;
  kpis: Kpi[];
  tours: TourRow[];
  vehicles: VehicleRow[];
  drivers: DriverRow[];
  notifications: Notification[];
  depots: Depot[];
  orders_summary: Record<string, number>;
}

export type FinancePeriod = "today" | "yesterday" | "week" | "month" | "custom";

export interface Finance {
  meta: Meta;
  period: FinancePeriod;
  from: string;
  to: string;
  data_available_from: string;
  incomplete: boolean;
  includes_forecast: boolean;
  tours: number;
  orders: number;
  km: number;
  fuel_liters: number;
  co2_kg: number;
  costs: {
    fuel: number;
    labor: number;
    toll: number;
    vehicle: number;
    total: number;
    planned_total: number;
  };
  revenue: number;
  contribution_margin: number;
  margin_percent: number | null;
  cost_per_km: number | null;
  cost_per_order: number | null;
  series: { date: string; cost: number; revenue: number; forecast: boolean }[];
}
