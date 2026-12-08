"""Domänenmodell des Transport-Management-Systems.

Bezeichner sind englisch (stabile API), Beschriftungen liegen im Frontend (i18n).
Alle Zeitpunkte sind zeitzonenbehaftet (UTC-fähig); Geldbeträge in Euro, Strecken in km.
"""

from __future__ import annotations

from datetime import date, datetime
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
        {OrderStatus.PICKUP, OrderStatus.PLANNED, OrderStatus.OPEN, OrderStatus.CANCELLED}
    ),
    OrderStatus.PICKUP: frozenset({OrderStatus.IN_TRANSIT, OrderStatus.DELAYED, OrderStatus.OPEN}),
    # Rückfall auf "open": Zustellung gescheitert bzw. Auftrag aus der Tour genommen
    OrderStatus.IN_TRANSIT: frozenset(
        {OrderStatus.DELIVERED, OrderStatus.DELAYED, OrderStatus.OPEN}
    ),
    OrderStatus.DELAYED: frozenset(
        {OrderStatus.IN_TRANSIT, OrderStatus.DELIVERED, OrderStatus.OPEN}
    ),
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
    ABORTED = "aborted"
    CANCELLED = "cancelled"


ACTIVE_TOUR_STATUSES = frozenset(
    {TourStatus.DRAFT, TourStatus.RELEASED, TourStatus.ASSIGNED, TourStatus.IN_PROGRESS}
)
RELEASED_STATUSES = frozenset({TourStatus.RELEASED, TourStatus.ASSIGNED})


class Role(StrEnum):
    ADMIN = "admin"
    DISPATCHER = "dispatcher"
    CONTROLLING = "controlling"
    DRIVER = "driver"
    VIEWER = "viewer"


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
    depot_id: str | None = None
    contact_name: str | None = None
    email: str | None = None
    phone: str | None = None
    # Preisliste: Grundpreis + km (Depot -> Lieferort, Straße geschätzt) + Palettenstellplätze
    price_base_eur: float = 40.0
    price_per_km_eur: float = 1.15
    price_per_pallet_eur: float = 11.0
    payment_terms_days: int = 30
    active: bool = True
    notes: str | None = None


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


class MaintenanceEntry(BaseModel):
    day: date
    kind: str  # Inspektion | Reparatur | Reifen | HU/AU | Sonstiges
    odometer_km: int | None = None
    note: str | None = None
    cost_eur: float | None = None


class Vehicle(BaseModel):
    id: str
    plate: str
    type: VehicleType
    depot_id: str
    odometer_km: int
    availability: VehicleAvailability
    maintenance_status: str
    maintenance_due_km: int
    maintenance_due_date: date | None = None
    maintenance_log: list[MaintenanceEntry] = Field(default_factory=list)
    driver_id: str | None = None
    telematics: str = "simuliert"
    active: bool = True
    notes: str | None = None


class Absence(BaseModel):
    start: date
    end: date
    reason: str


class DutyEntry(BaseModel):
    """Beginn einer Tätigkeit im Tätigkeitsprotokoll (gilt bis zum nächsten Eintrag)."""

    at: datetime
    activity: str  # driving | work | available | break | rest
    source: str = "driver_app"  # driver_app | tour | dispatch | simulated
    tour_id: str | None = None


class DeviceBinding(BaseModel):
    """Kopplung eines Fahrergeräts (je Fahrer höchstens eines, je Gerät höchstens ein Fahrer)."""

    id: str  # Kennung der Kopplung, steht im Sitzungstoken des Geräts
    device_id: str | None = None  # zufällige Gerätekennung der App (kein Hardwaremerkmal)
    client: str = "unknown"  # android | browser | unknown
    paired_at: datetime


class DeviceRevocation(BaseModel):
    id: str  # Kennung der beendeten Kopplung
    reason: str  # unpaired | replaced | moved
    at: datetime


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
    absences: list[Absence] = Field(default_factory=list)
    active: bool = True
    notes: str | None = None
    duty_log: list[DutyEntry] = Field(default_factory=list)  # Tätigkeitsprotokoll (35 Tage)
    device: DeviceBinding | None = None
    revoked_devices: list[DeviceRevocation] = Field(default_factory=list)

    def absence_on(self, day: date) -> Absence | None:
        return next((a for a in self.absences if a.start <= day <= a.end), None)


class Depot(BaseModel):
    id: str
    name: str
    location: Location
    opening_from: str = "05:00"
    opening_to: str = "20:00"
    active: bool = True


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
    depot_id: str | None = None
    reference: str | None = None  # Bestell- bzw. Lieferscheinnummer des Kunden


class TourStop(BaseModel):
    sequence: int
    kind: str  # "depot_start" | "delivery" | "transfer" | "depot_end"
    order_id: str | None
    location: Location
    planned_arrival: datetime
    planned_service_start: datetime
    planned_departure: datetime
    service_minutes: float
    window: TimeWindow | None = None
    distance_from_prev_km: float = 0.0
    drive_minutes_from_prev: float = 0.0
    # Ausführung (Ist): gemeldet über die Fahrer-App bzw. beim Einfrieren der Simulation
    id: str = ""
    actual_arrival: datetime | None = None
    actual_departure: datetime | None = None
    exec_status: str = "open"  # open | arrived | done | failed
    pod_name: str | None = None  # Empfänger (Zustellnachweis)
    exec_note: str | None = None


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


class PositionPing(BaseModel):
    at: datetime
    lat: float
    lng: float
    source: str = "driver_app"  # driver_app | simulator | telematics


class ResumeStop(BaseModel):
    """Restplan eines offenen Stopps ab dem Fortsetzungszeitpunkt (Simulationsgrundlage)."""

    stop_id: str
    arrival: datetime
    service_start: datetime
    departure: datetime
    distance_from_prev_km: float
    drive_minutes_from_prev: float


class SimResume(BaseModel):
    """Fortsetzung der Simulation nach einer Planänderung oder Szenario-Auslösung (Demo).

    Erledigte Stopps sind als Ist-Zeiten eingefroren; der Rest wird ab ``at`` von der
    Position (lat, lng) aus nach ``stops`` simuliert. Verspätungen werden weiterhin gegen
    die verbindlichen Planzeiten der Tour gemessen.
    """

    at: datetime
    lat: float
    lng: float
    drive_since_break_minutes: float = 0.0
    driven_minutes: float = 0.0
    driven_km: float = 0.0
    scenario: Scenario = Field(default_factory=lambda: Scenario())
    stops: list[ResumeStop] = Field(default_factory=list)
    breaks: list[PlannedBreak] = Field(default_factory=list)  # Indizes im Restplan
    traveled: list[LatLng] = Field(default_factory=list)  # Weg bis zur Fortsetzung


class TourExecution(BaseModel):
    mode: str = "simulated"  # simulated (Demo) | reported (Fahrer-App/Telematik)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    aborted_at: datetime | None = None
    abort_reason: str | None = None
    resume: SimResume | None = None
    pings: list[PositionPing] = Field(default_factory=list)
    activity: str | None = None  # gemeldete Tätigkeit: driving | break | unloading
    activity_since: datetime | None = None
    last_break_end: datetime | None = None


class Tour(BaseModel):
    id: str
    number: str
    version: int = 1
    rev: int = 0  # Änderungszähler (optimistische Sperre, Zwischenspeicher)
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
    # streckenunabhängiger Anteil der Fahrzeugkosten (None: unbekannt, ältere Datenstände)
    vehicle_fixed_eur: float | None = None
    revenue_eur: float
    load_weight_kg: float
    load_pallets: int
    load_volume_m3: float
    optimization_mode: str = "TOTAL_COST"
    optimizer: str = "OR-Tools (bestehender Routenoptimierer)"
    scenario: Scenario = Field(default_factory=Scenario)
    history: list[StatusChange] = Field(default_factory=list)
    simulated: bool = True
    execution: TourExecution = Field(default_factory=TourExecution)
    notes: str | None = None
    window_violations_planned: int = 0

    @property
    def service_date(self) -> date:
        from ..timeplan import LOCAL_TZ

        return self.planned_start.astimezone(LOCAL_TZ).date()


class IncidentNote(BaseModel):
    at: datetime
    user: str
    text: str


class Message(BaseModel):
    """Kurznachricht zwischen Disposition und Fahrer (Fahrer-App)."""

    id: str
    driver_id: str
    tour_id: str | None = None
    sender: str  # dispatch | driver
    author: str
    text: str
    at: datetime
    read_at: datetime | None = None  # vom Empfänger gelesen


class Incident(BaseModel):
    """Bearbeitungsstand eines Ereignisses (Control Tower)."""

    id: str
    kind: str
    severity: str
    title: str
    message: str
    tour_id: str | None = None
    order_id: str | None = None
    vehicle_id: str | None = None
    driver_id: str | None = None
    status: str = "open"  # open | acknowledged | in_progress | resolved
    assignee: str | None = None
    source: str = "rule"  # rule | driver_report
    first_seen: datetime
    updated_at: datetime
    resolved_at: datetime | None = None
    notes: list[IncidentNote] = Field(default_factory=list)


class Proposal(BaseModel):
    """Änderungsvorschlag; wirksam erst nach Bestätigung durch den Disponenten."""

    id: str
    kind: str  # reoptimize | replacement | auto_plan
    title: str
    created_at: datetime
    created_by: str
    status: str = "pending"  # pending | accepted | rejected | stale
    tour_id: str | None = None
    base_rev: int | None = None
    summary: dict[str, object] = Field(default_factory=dict)
    tours: list[Tour] = Field(default_factory=list)
    unassigned: list[dict[str, str]] = Field(default_factory=list)
    decided_at: datetime | None = None
    decided_by: str | None = None


class AuditEntry(BaseModel):
    id: str
    at: datetime
    user: str
    role: str
    action: str
    entity: str
    entity_id: str | None = None
    detail: str | None = None


class User(BaseModel):
    id: str
    email: str
    name: str
    role: Role
    password_hash: str
    driver_id: str | None = None
    active: bool = True
    created_at: datetime
    last_login: datetime | None = None
