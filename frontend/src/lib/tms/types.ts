/** Antworttypen der TMS-Schnittstellen (/api/tms/*), Spiegel der Backend-Darstellung. */

export type LiveState = "planned" | "on_time" | "en_route" | "risk" | "critical" | "no_signal";
export type Severity = "info" | "warning" | "critical";
export type KpiStatus = "good" | "warning" | "critical" | "neutral";

export interface LatLng {
  lat: number;
  lng: number;
}

export interface Meta {
  source: "demo" | "live";
  simulated: boolean;
  day: string;
  now: string;
  clock: { running: boolean; speed: number; controllable: boolean };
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
  /** Ansprechpartner des Kunden (Lieferstopps) */
  contact?: { name: string | null; phone: string | null; email: string | null } | null;
  /** letzte vermerkte Kundenbenachrichtigung */
  notified_at?: string | null;
}

export type ForecastState = "ok" | "warning" | "violation";

export interface ForecastCheck {
  key: "drive" | "work" | "shift";
  label: string;
  minutes: number;
  limit: number;
  warn: number;
  state: ForecastState;
  basis: string;
}

/** Prognose einer laufenden Tour: Restplan, Mehrstrecke, Mehrkosten, Tagesgrenzen. */
export interface TourForecast {
  /** gps: Restplan ab GPS-Position neu berechnet; plan: Fortschreibung des Plans */
  source: "gps" | "plan";
  extra_km: number;
  extra_drive_minutes: number;
  end_delay_minutes: number;
  planned_work_minutes: number;
  work_minutes: number;
  extra_work_minutes: number;
  drive_minutes: number;
  shift_minutes: number;
  break_minutes: number;
  state: ForecastState;
  checks: ForecastCheck[];
  breaks: { start: string; minutes: number }[];
  path: LatLng[];
  extra_cost: CostBreakdown | null;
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
  rev: number;
  execution_mode: "simulated" | "reported";
  stored_status: string;
  started: boolean;
  notes: string | null;
  load_pallets: number;
  load_weight_kg: number;
  window_violations_planned: number;
  position_source: string;
  /** Abstand der GPS-Position von der Planstrecke (km), nur bei gemeldeten Touren */
  off_route_km?: number | null;
  forecast?: TourForecast | null;
  /** Weiterfahrt nach Panne (Stillstand) */
  resume_at?: string | null;
  service_date: string;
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

export interface MaintenanceEntry {
  day: string;
  kind: string;
  odometer_km: number | null;
  note: string | null;
  cost_eur: number | null;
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
  stored_availability: "available" | "in_use" | "maintenance" | "breakdown";
  tour_number: string | null;
  maintenance_due_km: number;
  maintenance_due_date: string | null;
  maintenance_log: MaintenanceEntry[];
  license_class: string;
  active: boolean;
  notes: string | null;
}

/** Verbindungsstatus des Fahrergeräts (reale Uhrzeit, nur Arbeitsspeicher des Servers). */
export interface DeviceInfo {
  client: "android" | "browser" | "unknown";
  paired_at: string | null;
  paired_seconds_ago: number | null;
  last_seen: string;
  seen_seconds_ago: number;
  state: "online" | "idle" | "offline";
  gps_seconds_ago: number | null;
  gps_source: string | null;
  gps_active: boolean;
  /** letzter Gerätestandort (Standortfreigabe der Fahrer-App) */
  position?: { lat: number; lng: number; accuracy_m: number | null; at: string | null } | null;
  /** offene Standortanfrage der Disposition */
  location_requested_at?: string | null;
}

/** Bestehende Kopplung eines Fahrergeräts (gespeichert; je Gerät höchstens ein Fahrer). */
export interface DeviceBindingInfo {
  paired_at: string;
  client: DeviceInfo["client"];
}

export interface DriverRow {
  id: string;
  name: string;
  device?: DeviceInfo | null;
  device_binding?: DeviceBindingInfo | null;
  /** ungelesene Nachrichten des Fahrers an die Disposition */
  unread_messages?: number;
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
  planned_end?: string | null;
  delay_minutes?: number | null;
  end_delay_minutes?: number | null;
  duty_forecast?: {
    state: ForecastState;
    work_minutes: number;
    drive_minutes: number;
    shift_minutes: number;
    exceeded: string[];
  } | null;
  position: LatLng | null;
  place: string | null;
  last_update: string | null;
  connection: "online" | "offline" | "none";
  remaining_drive_day_minutes: number;
  remaining_drive_block_minutes: number;
  driven_minutes: number;
  drive_time_source: "estimated" | "protocol" | "tachograph";
  duty_violations?: string[];
  completed_tours_30d: number;
  simulated: boolean;
  phone: string;
  email: string;
  absences: Absence[];
  shift_start: string;
  shift_end: string;
  active: boolean;
  notes: string | null;
  tours_today: { id: string; number: string; phase: string; start: string; end: string }[];
}

export interface Absence {
  start: string;
  end: string;
  reason: string;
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
  pending_proposals: number;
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

// ------------------------------------------------------------------ Phasen 2–6

export interface Location {
  name: string;
  address: string;
  city: string;
  lat: number;
  lng: number;
}

export interface StatusChange {
  at: string;
  status: string;
  note: string | null;
}

export interface OrderRow {
  id: string;
  number: string;
  customer_id: string;
  customer: string;
  depot_id: string | null;
  pickup_city: string;
  delivery: Location;
  delivery_city: string;
  delivery_address: string;
  delivery_window_start: string;
  delivery_window_end: string;
  priority: "normal" | "high" | "urgent";
  weight_kg: number;
  volume_m3: number;
  pallets: number;
  loading_minutes: number;
  unloading_minutes: number;
  requirements: string[];
  notes: string | null;
  reference: string | null;
  price_eur: number;
  status: string;
  planning_status: string;
  tour_id: string | null;
  tour_number: string | null;
  driver_id: string | null;
  created_at: string;
  history: StatusChange[];
}

export interface CustomerRow {
  id: string;
  name: string;
  segment: string;
  city: string;
  sites: Location[];
  depot_id: string | null;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  price_base_eur: number;
  price_per_km_eur: number;
  price_per_pallet_eur: number;
  payment_terms_days: number;
  active: boolean;
  notes: string | null;
  open_orders: number;
}

export interface DepotFull {
  id: string;
  name: string;
  location: Location;
  opening_from: string;
  opening_to: string;
  active: boolean;
}

export interface VehicleType {
  code: string;
  label: string;
  payload_kg: number;
  volume_m3: number;
  pallets: number;
  length_m: number;
  width_m: number;
  height_m: number;
  fuel_type: string;
  consumption_l_per_100km: number;
  cost_per_km_eur: number;
  fixed_cost_per_day_eur: number;
  toll_eur_per_km: number;
  avg_speed_kmh: number;
  license_class: string;
}

export interface DispatchData {
  meta: Meta;
  date: string;
  tours: TourRow[];
  vehicles: {
    id: string;
    plate: string;
    type: string;
    type_code: string;
    depot_id: string;
    availability: string;
    pallets: number;
    payload_kg: number;
    license_class: string;
    driver_id: string | null;
    active: boolean;
  }[];
  drivers: {
    id: string;
    name: string;
    depot_id: string;
    license_classes: string[];
    shift_start: string;
    shift_end: string;
    vehicle_id: string | null;
    absence: string | null;
    status: string;
    active: boolean;
  }[];
  depots: {
    id: string;
    name: string;
    opening_from: string;
    opening_to: string;
    active: boolean;
  }[];
  orders: OrderRow[];
}

export interface ProposalStop {
  kind: string;
  order_id: string | null;
  name: string;
  city: string;
  arrival: string;
  exec_status: string;
  window_end: string | null;
  lat: number;
  lng: number;
}

export interface ProposalTour {
  id: string;
  number: string;
  driver_id: string | null;
  vehicle_id: string | null;
  planned_start: string;
  planned_end: string;
  distance_km: number;
  cost: number;
  revenue: number;
  pallets: number;
  window_violations: number;
  stops: ProposalStop[];
}

export interface Proposal {
  id: string;
  kind: "reoptimize" | "replacement" | "auto_plan";
  title: string;
  status: "pending" | "accepted" | "rejected" | "stale";
  created_at: string;
  created_by: string;
  tour_id: string | null;
  summary: Record<string, unknown>;
  unassigned: { order_id: string; number: string; reason: string }[];
  decided_at: string | null;
  decided_by: string | null;
  tours: ProposalTour[];
}

export interface Incident extends Notification {
  status: "open" | "acknowledged" | "in_progress" | "resolved";
  assignee: string | null;
  notes: { at: string; user: string; text: string }[];
  source: "rule" | "driver_report";
  active: boolean;
  first_seen: string;
  resolved_at?: string | null;
}

export interface AuditEntry {
  id: string;
  at: string;
  user: string;
  role: string;
  action: string;
  entity: string;
  entity_id: string | null;
  detail: string | null;
}

export interface UserRow {
  id: string;
  email: string;
  name: string;
  role: string;
  driver_id: string | null;
  active: boolean;
  created_at: string;
  last_login: string | null;
}

export interface SettingsData {
  meta: Meta;
  settings: Record<string, number> & { vehicle_types: VehicleType[] };
  limits: Record<string, { min: number; max: number }>;
  storage: string;
  geocoder: string;
}

export interface GroupStats {
  key: string;
  label: string;
  tours: number;
  deliveries: number;
  otd: number | null;
  km: number;
  cost: number;
  revenue: number;
  margin: number;
  margin_percent: number | null;
  cost_per_km: number | null;
  utilization: number | null;
  avg_delay: number | null;
  pallets: number;
}

export interface Analytics {
  meta: Meta;
  period: FinancePeriod;
  from: string;
  to: string;
  series: {
    date: string;
    tours: number;
    deliveries: number;
    otd: number | null;
    cost: number;
    revenue: number;
    km: number;
    cost_per_km: number | null;
    utilization: number | null;
    saved_km: number;
    forecast: boolean;
  }[];
  by_depot: GroupStats[];
  by_driver: GroupStats[];
  by_vehicle_type: GroupStats[];
  by_customer: GroupStats[];
  late_deliveries: {
    order: string;
    customer: string;
    tour: string;
    date: string;
    delay_minutes: number;
    city: string;
  }[];
  cost_allocation: string;
}

export interface DriverStop {
  id: string;
  sequence: number;
  kind: string;
  name: string;
  address: string;
  city: string;
  lat: number;
  lng: number;
  planned_arrival: string;
  eta: string | null;
  window_start: string | null;
  window_end: string | null;
  service_minutes: number;
  exec_status: "open" | "arrived" | "done" | "failed" | "transferred";
  actual_arrival: string | null;
  actual_departure: string | null;
  order_number: string | null;
  customer: string | null;
  contact: string | null;
  pallets: number | null;
  weight_kg: number | null;
  reference: string | null;
  requirements: string[];
  notes: string | null;
  pod_name: string | null;
  exec_note: string | null;
}

export interface DriverTour {
  id: string;
  number: string;
  status: string;
  mode: "simulated" | "reported";
  phase: string;
  planned_start: string;
  planned_end: string;
  eta_end: string | null;
  delay_minutes: number;
  vehicle: { id: string; plate: string; type: string } | null;
  depot: string;
  activity: string | null;
  started_at: string | null;
  aborted: boolean;
  remaining_drive_block_minutes: number;
  remaining_drive_day_minutes: number;
  breaks: { after_sequence: number; start: string; minutes: number }[];
  stops: DriverStop[];
  notes: string | null;
  simulated: boolean;
}

export type DutyActivity = "driving" | "work" | "available" | "break" | "rest";

export interface DutyCheck {
  key: string;
  label: string;
  value_minutes: number;
  limit_minutes: number;
  remaining_minutes: number;
  state: "ok" | "warn" | "violation";
  basis: string;
  hint: string;
  due_at?: string | null;
  break_minutes?: number;
}

export interface DutyStatus {
  at: string;
  activity: DutyActivity | "unknown" | null;
  activity_label: string;
  activity_since: string | null;
  activity_source: string | null;
  coverage_since: string | null;
  in_daily_rest: boolean;
  rest_running_minutes: number;
  shift_start: string | null;
  shift_start_assumed: boolean;
  checks: DutyCheck[];
  daily_rest: {
    state: "ok" | "warn" | "violation";
    last_minutes: number | null;
    reduced_used: number;
    reduced_allowed: boolean;
    latest_start_reduced: string | null;
    latest_start_regular: string | null;
    basis: string;
  };
  weekly_rest: { last_end: string | null; latest_start: string | null; basis: string };
  totals: { driving: number; work: number; available: number; breaks: number };
  violations: string[];
  timeline: {
    start: string;
    end: string;
    activity: string;
    minutes: number;
    source: string;
  }[];
  driver: { id: string; name: string };
  simulated: boolean;
}

/** Kurznachricht zwischen Disposition und Fahrer */
export interface ChatMessage {
  id: string;
  driver_id: string;
  tour_id: string | null;
  sender: "dispatch" | "driver";
  author: string;
  text: string;
  at: string;
  read_at: string | null;
}
