"""Datenmodelle (Pydantic) für Anfrage und Antwort von /api/optimize."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"

# Grenze der Routes API: Bei Wegpunkten als Adresse oder Place-ID darf die Summe aus
# Start- und Zielpunkten der Matrix 50 nicht überschreiten (25 x 25 = 625 Elemente).
MAX_STOPS = 25


class OptimizationMode(StrEnum):
    TIME = "TIME"
    DISTANCE = "DISTANCE"
    TOTAL_COST = "TOTAL_COST"


class Stop(BaseModel):
    address: str = Field(..., min_length=1, max_length=500)
    service_time_minutes: float = Field(0, ge=0, le=24 * 60)
    place_id: str | None = Field(
        None, description="Optionale Google Place-ID aus der Autovervollständigung"
    )
    time_window_start: str | None = Field(
        None, pattern=HHMM, description="Hartes Zeitfenster: frühester Bedienbeginn (HH:MM)"
    )
    time_window_end: str | None = Field(
        None, pattern=HHMM, description="Hartes Zeitfenster: spätester Bedienbeginn (HH:MM)"
    )

    @field_validator("address")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Adresse darf nicht leer sein")
        return value

    @field_validator("time_window_start", "time_window_end", mode="before")
    @classmethod
    def _empty_to_none(cls, value: object) -> object:
        return None if value in ("", None) else value

    @model_validator(mode="after")
    def _window_order(self) -> Stop:
        start, end = self.time_window_start, self.time_window_end
        if start and end and start >= end:
            raise ValueError("Zeitfenster: Beginn muss vor dem Ende liegen")
        return self


class EmissionType(StrEnum):
    """Antriebsart für die Kraftstoffschätzung der Routes API (FUEL_EFFICIENT-Route)."""

    GASOLINE = "GASOLINE"
    DIESEL = "DIESEL"
    HYBRID = "HYBRID"
    ELECTRIC = "ELECTRIC"


class OptimizeRequest(BaseModel):
    """Erster Stopp = Startpunkt, letzter Stopp = Ziel; dazwischen wird optimiert."""

    stops: list[Stop] = Field(..., min_length=2, max_length=MAX_STOPS)
    fuel_consumption_l_per_100km: float = Field(7.5, ge=0, le=100)
    fuel_price_eur_per_l: float = Field(1.75, ge=0, le=20)
    hourly_wage_eur: float = Field(25.0, ge=0, le=1000)
    mode: OptimizationMode = OptimizationMode.TOTAL_COST
    emission_type: EmissionType = EmissionType.GASOLINE
    start_time: datetime | None = Field(
        None,
        description="Geplante Abfahrt (lokale Zeit Europe/Berlin, z. B. 2026-12-01T07:30); "
        "leer = jetzt. Zeitfenster gelten für den Tag der Abfahrt.",
    )
    breaks_enabled: bool = Field(
        True, description="Lenkzeitunterbrechung nach VO (EG) 561/2006 einplanen"
    )
    max_shift_hours: float | None = Field(
        10.0, ge=1, le=24, description="Maximale Schichtlänge in Stunden (leer = keine Grenze)"
    )
    time_profile_enabled: bool = Field(
        True, description="Tageszeitabhängige Fahrzeiten (Verkehrsganglinie)"
    )


class LatLng(BaseModel):
    lat: float
    lng: float


class Leg(BaseModel):
    """Ein Streckenabschnitt von Stopp ``from_index`` zu Stopp ``to_index``.

    Die Indizes beziehen sich auf die Reihenfolge der Eingabeliste.
    """

    from_index: int
    to_index: int
    distance_km: float
    driving_minutes: float
    service_minutes: float
    total_minutes: float
    fuel_liters: float
    fuel_cost_eur: float
    labor_cost_eur: float
    total_cost_eur: float


class ScheduleStop(BaseModel):
    position: int
    input_index: int
    arrival: datetime
    service_start: datetime
    departure: datetime
    wait_minutes: float
    late_minutes: float
    window_start: str | None = None
    window_end: str | None = None


class ScheduleBreak(BaseModel):
    after_position: int = Field(
        ..., description="Pause nach dem Stopp an dieser Position (1-basiert)"
    )
    start: datetime
    minutes: float


class TimePlan(BaseModel):
    start: datetime
    end: datetime
    stops: list[ScheduleStop]
    breaks: list[ScheduleBreak]
    driving_minutes: float
    waiting_minutes: float
    break_minutes: float
    service_minutes: float
    shift_minutes: float
    window_violations: int
    late_minutes: float
    shift_exceeded: bool
    driving_limit_exceeded: bool


class RouteSummary(BaseModel):
    order: list[int]
    distance_km: float
    driving_minutes: float
    service_minutes: float
    waiting_minutes: float = 0.0
    break_minutes: float = 0.0
    total_minutes: float
    fuel_liters: float
    fuel_cost_eur: float
    labor_cost_eur: float
    total_cost_eur: float
    legs: list[Leg]
    timeplan: TimePlan | None = None


class Savings(BaseModel):
    """Differenz Original minus optimiert (positiv = Ersparnis)."""

    driving_minutes: float
    driving_percent: float
    total_minutes: float
    total_percent: float
    distance_km: float
    distance_percent: float
    fuel_liters: float
    fuel_cost_eur: float
    labor_cost_eur: float
    total_cost_eur: float
    total_cost_percent: float


class OrderedStop(BaseModel):
    position: int = Field(..., description="1-basierte Position in der optimierten Route")
    input_index: int
    address: str
    service_time_minutes: float
    location: LatLng | None = None


class RouteGeometry(BaseModel):
    """Detailroute aus computeRoutes, zusammengesetzt aus allen Abschnitten."""

    label: str
    distance_km: float
    driving_minutes: float
    fuel_liters_estimate: float | None = None
    path: list[LatLng]
    differs_from_primary: bool = False


class OptimizeResponse(BaseModel):
    mode: OptimizationMode
    original: RouteSummary
    optimized: RouteSummary
    savings: Savings
    stops: list[OrderedStop]
    primary_route: RouteGeometry | None
    alternative_route: RouteGeometry | None
    google_maps_urls: list[str]
    traffic_aware: bool = Field(
        False, description="True, wenn Fahrzeiten die aktuelle Verkehrslage berücksichtigen"
    )
    traffic_forecast: bool = Field(
        False,
        description="True, wenn Google eine Verkehrsprognose für eine spätere Abfahrt lieferte",
    )
    time_dependent: bool = Field(
        False, description="True, wenn Fahrzeiten tageszeitabhängig bewertet wurden"
    )
    start_time: datetime | None = None
    warnings: list[str] = Field(default_factory=list)
