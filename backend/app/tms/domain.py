"""Domänenmodell des Transport-Management-Systems.

Bezeichner sind englisch (stabile API), Beschriftungen liegen im Frontend (i18n).
Alle Zeitpunkte sind zeitzonenbehaftet (UTC-fähig); Geldbeträge in Euro, Strecken in km.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class OrderStatus(StrEnum):
    NEW = "new"
    OPEN = "open"
    PLANNED = "planned"
    ASSIGNED = "assigned"
    PICKUP = "pickup"
    IN_TRANSIT = "in_transit"
    DELIVERED = "delivered"
    DELAYED = "delayed"
    CANCELLED = "cancelled"


# Zulässige Statusübergänge (endlicher Automat). Grundlage für Validierung und Historie.
ORDER_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.NEW: frozenset({OrderStatus.OPEN, OrderStatus.CANCELLED}),
    OrderStatus.OPEN: frozenset({OrderStatus.PLANNED, OrderStatus.CANCELLED}),
    OrderStatus.PLANNED: frozenset({OrderStatus.ASSIGNED, OrderStatus.OPEN, OrderStatus.CANCELLED}),
    OrderStatus.ASSIGNED: frozenset(
        {OrderStatus.PICKUP, OrderStatus.PLANNED, OrderStatus.CANCELLED}
    ),
    OrderStatus.PICKUP: frozenset({OrderStatus.IN_TRANSIT, OrderStatus.DELAYED}),
    OrderStatus.IN_TRANSIT: frozenset({OrderStatus.DELIVERED, OrderStatus.DELAYED}),
    OrderStatus.DELAYED: frozenset({OrderStatus.IN_TRANSIT, OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}


class InvalidTransition(ValueError):
    pass


def check_transition(current: OrderStatus, target: OrderStatus) -> None:
    if target not in ORDER_TRANSITIONS[current]:
        raise InvalidTransition(f"Statuswechsel {current} -> {target} ist nicht zulässig")


class TourStatus(StrEnum):
    DRAFT = "draft"
    RELEASED = "released"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class DriverStatus(StrEnum):
    AVAILABLE = "available"
    DRIVING = "driving"
    LOADING = "loading"
    BREAK = "break"
    UNAVAILABLE = "unavailable"
    OFFLINE = "offline"


class VehicleAvailability(StrEnum):
    AVAILABLE = "available"
    IN_USE = "in_use"
    MAINTENANCE = "maintenance"
    BREAKDOWN = "breakdown"


class LiveState(StrEnum):
    """Ampelstatus für Karte und Tabellen (Farbcodierung im Frontend)."""

    PLANNED = "planned"  # grau: noch nicht gestartet
    ON_TIME = "on_time"  # grün: pünktlich abgeschlossen
    EN_ROUTE = "en_route"  # blau: unterwegs, im Plan
    RISK = "risk"  # orange: Verspätungsrisiko
    CRITICAL = "critical"  # rot: kritische Verspätung / Ausfall
    NO_SIGNAL = "no_signal"  # grau: keine Verbindung


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Priority(StrEnum):
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class LatLng(BaseModel):
    lat: float
    lng: float


class Location(BaseModel):
    name: str
    address: str
    city: str
    lat: float
    lng: float


class TimeWindow(BaseModel):
    start: datetime
    end: datetime


class StatusChange(BaseModel):
    at: datetime
    status: str
    note: str | None = None


class Customer(BaseModel):
    id: str
    name: str
    segment: str
    city: str
    sites: list[Location]


class VehicleType(BaseModel):
    code: str
    label: str
    payload_kg: int
    volume_m3: float
    pallets: int
    length_m: float
    width_m: float
    height_m: float
    fuel_type: str
    consumption_l_per_100km: float
    cost_per_km_eur: float  # variable Fahrzeugkosten (Verschleiß, Reifen, Wartung)
    fixed_cost_per_day_eur: float  # Abschreibung, Versicherung, Steuer je Einsatztag
    toll_eur_per_km: float
    avg_speed_kmh: float
    license_class: str


class Vehicle(BaseModel):
    id: str
    plate: str
    type: VehicleType
    depot_id: str
    odometer_km: int
    availability: VehicleAvailability
    maintenance_status: str
    maintenance_due_km: int
    driver_id: str | None = None
    telematics: str = "simuliert"


class Driver(BaseModel):
    id: str
    name: str
    phone: str
    email: str
    license_classes: list[str]
    depot_id: str
    shift_start: str  # HH:MM
    shift_end: str
    status: DriverStatus
    vehicle_id: str | None = None
    completed_tours_30d: int = 0
    absence_reason: str | None = None


class Depot(BaseModel):
    id: str
    name: str
    location: Location


class Order(BaseModel):
    id: str
    number: str
    customer_id: str
    pickup: Location
    delivery: Location
    pickup_window: TimeWindow
    delivery_window: TimeWindow
    priority: Priority
    weight_kg: float
    volume_m3: float
    pallets: int
    loading_minutes: float
    unloading_minutes: float
    requirements: list[str] = Field(default_factory=list)
    notes: str | None = None
    price_eur: float
    status: OrderStatus
    tour_id: str | None = None
    driver_id: str | None = None
    created_at: datetime
    history: list[StatusChange] = Field(default_factory=list)
    archived: bool = False


class TourStop(BaseModel):
    sequence: int
    kind: str  # "depot_start" | "delivery" | "depot_end"
    order_id: str | None
    location: Location
    planned_arrival: datetime
    planned_service_start: datetime
    planned_departure: datetime
    service_minutes: float
    window: TimeWindow | None = None
    distance_from_prev_km: float = 0.0
    drive_minutes_from_prev: float = 0.0


class PlannedBreak(BaseModel):
    after_sequence: int
    start: datetime
    minutes: float


class CostBreakdown(BaseModel):
    fuel_eur: float
    labor_eur: float
    toll_eur: float
    vehicle_eur: float
    total_eur: float


class Scenario(BaseModel):
    """Simulierter Verlauf (nur Demo): bestimmt Ist-Abweichungen vom Plan."""

    kind: str = "normal"  # normal | delay | unplanned_stop | gps_lost | deviation | breakdown
    final_delay_minutes: float = 0.0
    event_at_share: float = 0.5  # Anteil der Planzeit, zu dem das Ereignis eintritt
    event_minutes: float = 0.0  # Dauer des ungeplanten Halts


class Tour(BaseModel):
    id: str
    number: str
    version: int = 1
    status: TourStatus
    depot_id: str
    driver_id: str | None
    vehicle_id: str | None
    stops: list[TourStop]
    breaks: list[PlannedBreak] = Field(default_factory=list)
    planned_start: datetime
    planned_end: datetime
    distance_km: float
    drive_minutes: float
    service_minutes: float
    reference_distance_km: float  # Eingangsreihenfolge (Referenzplanung)
    reference_drive_minutes: float
    reference_cost: CostBreakdown
    planned_cost: CostBreakdown
    revenue_eur: float
    load_weight_kg: float
    load_pallets: int
    load_volume_m3: float
    optimization_mode: str = "TOTAL_COST"
    optimizer: str = "OR-Tools (bestehender Routenoptimierer)"
    scenario: Scenario = Field(default_factory=Scenario)
    history: list[StatusChange] = Field(default_factory=list)
    simulated: bool = True
