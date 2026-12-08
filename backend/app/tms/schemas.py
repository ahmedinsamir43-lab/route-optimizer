"""Eingabemodelle der schreibenden TMS-Schnittstellen (Validierung an der Systemgrenze)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
LICENSES = ("B", "C1", "C1E", "C", "CE")


class Strict(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}


class LocationIn(Strict):
    name: str = Field(min_length=1, max_length=120)
    address: str = Field("", max_length=200)
    city: str = Field("", max_length=80)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


class CustomerIn(Strict):
    name: str = Field(min_length=2, max_length=120)
    segment: str = Field("Sonstige", max_length=60)
    city: str = Field("", max_length=80)
    depot_id: str | None = None
    contact_name: str | None = Field(None, max_length=80)
    email: str | None = Field(None, max_length=120, pattern=EMAIL)
    phone: str | None = Field(None, max_length=40)
    price_base_eur: float = Field(40.0, ge=0, le=10_000)
    price_per_km_eur: float = Field(1.15, ge=0, le=100)
    price_per_pallet_eur: float = Field(11.0, ge=0, le=1_000)
    payment_terms_days: int = Field(30, ge=0, le=180)
    active: bool = True
    notes: str | None = Field(None, max_length=1000)
    sites: list[LocationIn] = Field(min_length=1, max_length=50)


class DepotIn(Strict):
    code: str | None = Field(None, pattern=r"^[A-Z0-9]{2,6}$")
    name: str = Field(min_length=2, max_length=120)
    location: LocationIn
    opening_from: str = Field("05:00", pattern=HHMM)
    opening_to: str = Field("20:00", pattern=HHMM)
    active: bool = True


class VehicleIn(Strict):
    plate: str = Field(min_length=3, max_length=16)
    type_code: str
    depot_id: str
    odometer_km: int = Field(0, ge=0, le=5_000_000)
    maintenance_due_km: int = Field(60_000, ge=0, le=5_000_000)
    maintenance_due_date: date | None = None
    availability: Literal["available", "maintenance", "breakdown"] = "available"
    driver_id: str | None = None
    telematics: str = Field("keine", max_length=40)
    active: bool = True
    notes: str | None = Field(None, max_length=1000)


class MaintenanceIn(Strict):
    day: date
    kind: Literal["Inspektion", "Reparatur", "Reifen", "HU/AU", "Sonstiges"]
    odometer_km: int | None = Field(None, ge=0, le=5_000_000)
    note: str | None = Field(None, max_length=500)
    cost_eur: float | None = Field(None, ge=0, le=1_000_000)
    next_due_km: int | None = Field(None, ge=0, le=5_000_000)
    next_due_date: date | None = None
    release_vehicle: bool = False  # Fahrzeug nach Abschluss wieder verfügbar melden


class DriverIn(Strict):
    name: str = Field(min_length=2, max_length=80)
    phone: str = Field("", max_length=40)
    email: str = Field("", max_length=120)
    license_classes: list[Literal["B", "C1", "C1E", "C", "CE"]] = Field(min_length=1)
    depot_id: str
    shift_start: str = Field("06:00", pattern=HHMM)
    shift_end: str = Field("16:00", pattern=HHMM)
    vehicle_id: str | None = None
    status: Literal["available", "unavailable", "offline"] = "available"
    active: bool = True
    notes: str | None = Field(None, max_length=1000)


class AbsenceIn(Strict):
    start: date
    end: date
    reason: str = Field(min_length=2, max_length=80)


class OrderIn(Strict):
    customer_id: str
    depot_id: str | None = None
    delivery: LocationIn
    delivery_date: date
    window_from: str = Field(pattern=HHMM)
    window_to: str = Field(pattern=HHMM)
    pallets: int = Field(ge=1, le=34)
    weight_kg: float = Field(gt=0, le=40_000)
    volume_m3: float | None = Field(None, ge=0, le=120)
    priority: Literal["normal", "high", "urgent"] = "normal"
    requirements: list[str] = Field(default_factory=list, max_length=10)
    notes: str | None = Field(None, max_length=1000)
    reference: str | None = Field(None, max_length=60)
    price_eur: float | None = Field(None, ge=0, le=100_000)
    loading_minutes: float | None = Field(None, ge=0, le=240)
    unloading_minutes: float | None = Field(None, ge=0, le=240)
    status: Literal["new", "open"] = "open"


class OrderStatusIn(Strict):
    status: Literal["new", "open", "cancelled"]
    note: str | None = Field(None, max_length=300)


class TourIn(Strict):
    depot_id: str
    vehicle_id: str
    driver_id: str
    start: datetime
    order_ids: list[str] = Field(min_length=1, max_length=40)
    optimize: bool = True
    notes: str | None = Field(None, max_length=1000)


class TourPatch(Strict):
    vehicle_id: str | None = None
    driver_id: str | None = None
    start: datetime | None = None
    order_ids: list[str] | None = Field(None, max_length=40)
    optimize: bool = True
    notes: str | None = Field(None, max_length=1000)


class TourOrdersIn(Strict):
    add: list[str] = Field(default_factory=list, max_length=20)
    remove: list[str] = Field(default_factory=list, max_length=40)
    optimize: bool = True


class ReplacementIn(Strict):
    vehicle_id: str | None = None
    driver_id: str | None = None


class AutoPlanIn(Strict):
    day: date
    depot_id: str
    order_ids: list[str] | None = None


class ReasonIn(Strict):
    reason: str | None = Field(None, max_length=300)


class IncidentActionIn(Strict):
    action: Literal["acknowledge", "start", "resolve", "reopen", "assign", "note"]
    note: str | None = Field(None, max_length=1000)
    assignee: str | None = Field(None, max_length=80)


class SimControlIn(Strict):
    action: Literal["start", "pause", "speed", "time", "reset"]
    speed: float | None = Field(None, ge=0, le=120)
    time: str | None = Field(None, pattern=HHMM)


class ScenarioIn(Strict):
    kind: Literal["traffic", "breakdown", "gps_lost", "unplanned_stop", "deviation", "clear"]
    minutes: float | None = Field(None, ge=1, le=240)


class DriverEventIn(Strict):
    """Zeitpunkt der Rückmeldung auf dem Gerät (Offline-Puffer); fehlt er, gilt die Serverzeit."""

    at: datetime | None = None


class StopCompleteIn(DriverEventIn):
    pod_name: str | None = Field(None, max_length=80)
    note: str | None = Field(None, max_length=300)


class StopFailIn(DriverEventIn):
    reason: str = Field(min_length=2, max_length=300)


class PositionIn(DriverEventIn):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(None, ge=0)
    source: Literal["driver_app", "simulator", "telematics"] = "driver_app"


class PositionPointIn(Strict):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(None, ge=0)
    at: datetime | None = None


class PositionBatchIn(Strict):
    points: list[PositionPointIn] = Field(min_length=1, max_length=500)
    source: Literal["driver_app", "simulator", "telematics"] = "driver_app"


class ActivityIn(DriverEventIn):
    activity: Literal["driving", "break", "unloading", "waiting"]


class DutyIn(DriverEventIn):
    activity: Literal["driving", "work", "available", "break", "rest"]


class DriverIncidentIn(DriverEventIn):
    kind: Literal["breakdown", "delay", "access", "damage", "accident", "other"]
    message: str = Field(min_length=2, max_length=500)


class UserIn(Strict):
    email: str = Field(max_length=120, pattern=EMAIL)
    name: str = Field(min_length=2, max_length=80)
    role: Literal["admin", "dispatcher", "controlling", "driver", "viewer"]
    password: str | None = Field(None, min_length=10, max_length=200)
    driver_id: str | None = None
    active: bool = True


class UserPatch(Strict):
    name: str | None = Field(None, min_length=2, max_length=80)
    role: Literal["admin", "dispatcher", "controlling", "driver", "viewer"] | None = None
    password: str | None = Field(None, min_length=10, max_length=200)
    driver_id: str | None = None
    active: bool | None = None


class LoginIn(Strict):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class DemoLoginIn(Strict):
    role: Literal["admin", "dispatcher", "controlling", "driver", "viewer"] = "dispatcher"
    sid: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    driver_id: str | None = None


class PairIn(Strict):
    driver_id: str = Field(min_length=1, max_length=32)


class MessageIn(Strict):
    text: str = Field(min_length=1, max_length=1000)
    driver_id: str | None = Field(default=None, max_length=32)  # Disposition: Empfänger
    tour_id: str | None = Field(default=None, max_length=40)


class MessageReadIn(Strict):
    driver_id: str | None = Field(default=None, max_length=32)


class PairRedeemIn(Strict):
    code: str = Field(pattern=r"^\d{6}$")


class PasswordChangeIn(Strict):
    current: str = Field(max_length=200)
    new: str = Field(min_length=10, max_length=200)


class SettingsIn(Strict):
    values: dict[str, object]

    @field_validator("values")
    @classmethod
    def not_empty(cls, v: dict[str, object]) -> dict[str, object]:
        if not v:
            raise ValueError("Keine Änderungen übergeben")
        return v
