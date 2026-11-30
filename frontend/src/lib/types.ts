export type OptimizationMode = "TIME" | "DISTANCE" | "TOTAL_COST";
export type EmissionType = "GASOLINE" | "DIESEL" | "HYBRID" | "ELECTRIC";

export interface StopInput {
  id: string;
  address: string;
  placeId?: string;
  serviceMinutes: number;
  /** Hartes Zeitfenster (HH:MM), leer = kein Fenster */
  windowStart?: string;
  windowEnd?: string;
}

export interface TimeSettings {
  /** datetime-local (YYYY-MM-DDTHH:MM), leer = jetzt */
  startTime: string;
  breaksEnabled: boolean;
  /** Stunden; NaN/leer = keine Grenze */
  maxShiftHours: number;
  timeProfileEnabled: boolean;
}

export interface CostSettings {
  consumption: number;
  fuelPrice: number;
  hourlyWage: number;
  emissionType: EmissionType;
}

export interface OptimizeRequest {
  stops: {
    address: string;
    service_time_minutes: number;
    place_id?: string | null;
    time_window_start?: string | null;
    time_window_end?: string | null;
  }[];
  fuel_consumption_l_per_100km: number;
  fuel_price_eur_per_l: number;
  hourly_wage_eur: number;
  mode: OptimizationMode;
  emission_type: EmissionType;
  start_time?: string | null;
  breaks_enabled: boolean;
  max_shift_hours: number | null;
  time_profile_enabled: boolean;
}

export interface ScheduleStop {
  position: number;
  input_index: number;
  arrival: string;
  service_start: string;
  departure: string;
  wait_minutes: number;
  late_minutes: number;
  window_start: string | null;
  window_end: string | null;
}

export interface ScheduleBreak {
  after_position: number;
  start: string;
  minutes: number;
}

export interface TimePlan {
  start: string;
  end: string;
  stops: ScheduleStop[];
  breaks: ScheduleBreak[];
  driving_minutes: number;
  waiting_minutes: number;
  break_minutes: number;
  service_minutes: number;
  shift_minutes: number;
  window_violations: number;
  late_minutes: number;
  shift_exceeded: boolean;
  driving_limit_exceeded: boolean;
}

export interface LatLng {
  lat: number;
  lng: number;
}

export interface Leg {
  from_index: number;
  to_index: number;
  distance_km: number;
  driving_minutes: number;
  service_minutes: number;
  total_minutes: number;
  fuel_liters: number;
  fuel_cost_eur: number;
  labor_cost_eur: number;
  total_cost_eur: number;
}

export interface RouteSummary {
  order: number[];
  distance_km: number;
  driving_minutes: number;
  service_minutes: number;
  waiting_minutes: number;
  break_minutes: number;
  total_minutes: number;
  fuel_liters: number;
  fuel_cost_eur: number;
  labor_cost_eur: number;
  total_cost_eur: number;
  legs: Leg[];
  timeplan: TimePlan | null;
}

export interface Savings {
  driving_minutes: number;
  driving_percent: number;
  total_minutes: number;
  total_percent: number;
  distance_km: number;
  distance_percent: number;
  fuel_liters: number;
  fuel_cost_eur: number;
  labor_cost_eur: number;
  total_cost_eur: number;
  total_cost_percent: number;
}

export interface OrderedStop {
  position: number;
  input_index: number;
  address: string;
  service_time_minutes: number;
  location: LatLng | null;
}

export interface RouteGeometry {
  label: string;
  distance_km: number;
  driving_minutes: number;
  fuel_liters_estimate: number | null;
  path: LatLng[];
  differs_from_primary: boolean;
}

export interface OptimizeResponse {
  mode: OptimizationMode;
  original: RouteSummary;
  optimized: RouteSummary;
  savings: Savings;
  stops: OrderedStop[];
  primary_route: RouteGeometry | null;
  alternative_route: RouteGeometry | null;
  google_maps_urls: string[];
  traffic_aware: boolean;
  traffic_forecast: boolean;
  time_dependent: boolean;
  start_time: string | null;
  warnings: string[];
}
