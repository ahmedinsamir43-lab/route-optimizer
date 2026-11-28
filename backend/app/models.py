"""Datenmodelle (Pydantic) für Anfrage und Antwort von /api/optimize."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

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

    @field_validator("address")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Adresse darf nicht leer sein")
        return value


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


class RouteSummary(BaseModel):
    order: list[int]
    distance_km: float
    driving_minutes: float
    service_minutes: float
    total_minutes: float
    fuel_liters: float
    fuel_cost_eur: float
    labor_cost_eur: float
    total_cost_eur: float
    legs: list[Leg]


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
    warnings: list[str] = Field(default_factory=list)
