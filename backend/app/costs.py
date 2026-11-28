"""Kosten- und Zeitberechnung je Streckenabschnitt und je Route.

Formeln je Abschnitt i -> j (Aufenthaltsdauer am Ziel-Stopp j eingeschlossen):

    Gesamtdauer_Abschnitt = Fahrzeit_Sekunden + service_time_minutes_j * 60
    Spritkosten           = (Meter / 1000) * (Verbrauch / 100) * Spritpreis
    Personalkosten        = (Gesamtdauer_Abschnitt / 3600) * Stundenlohn
    Gesamtkosten          = Spritkosten + Personalkosten

Die Aufenthaltsdauer am Startpunkt (z. B. Beladung) gehört zu keinem Abschnitt. Sie wird
einmalig der Einsatzzeit und den Personalkosten der Route zugeschlagen. Da der Startpunkt
fest ist, beeinflusst sie den Reihenfolgevergleich nicht.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import Leg, OptimizationMode, RouteSummary, Savings

# Kosten für nicht befahrbare Verbindungen; groß genug, um vom Solver gemieden zu werden,
# klein genug, um über 25 Abschnitte keinen int64-Überlauf zu erzeugen.
UNREACHABLE_COST = 10**12


@dataclass(frozen=True)
class CostParameters:
    fuel_consumption_l_per_100km: float
    fuel_price_eur_per_l: float
    hourly_wage_eur: float


@dataclass(frozen=True)
class TravelMatrix:
    """Distanz- und Fahrzeitmatrix; ``reachable[i][j]`` ist False ohne Route."""

    distance_m: list[list[int]]
    duration_s: list[list[int]]
    reachable: list[list[bool]]

    @property
    def size(self) -> int:
        return len(self.distance_m)


def compute_leg(
    matrix: TravelMatrix,
    service_minutes: list[float],
    params: CostParameters,
    i: int,
    j: int,
) -> Leg:
    meters = matrix.distance_m[i][j]
    driving_s = matrix.duration_s[i][j]
    service_s = service_minutes[j] * 60.0
    total_s = driving_s + service_s

    km = meters / 1000.0
    fuel_l = km * (params.fuel_consumption_l_per_100km / 100.0)
    fuel_cost = fuel_l * params.fuel_price_eur_per_l
    labor_cost = (total_s / 3600.0) * params.hourly_wage_eur

    return Leg(
        from_index=i,
        to_index=j,
        distance_km=km,
        driving_minutes=driving_s / 60.0,
        service_minutes=service_s / 60.0,
        total_minutes=total_s / 60.0,
        fuel_liters=fuel_l,
        fuel_cost_eur=fuel_cost,
        labor_cost_eur=labor_cost,
        total_cost_eur=fuel_cost + labor_cost,
    )


def summarize_route(
    order: list[int],
    matrix: TravelMatrix,
    service_minutes: list[float],
    params: CostParameters,
) -> RouteSummary:
    legs = [
        compute_leg(matrix, service_minutes, params, a, b)
        for a, b in zip(order, order[1:], strict=False)
    ]
    start_service_min = service_minutes[order[0]]
    start_labor = (start_service_min / 60.0) * params.hourly_wage_eur

    fuel_cost = sum(leg.fuel_cost_eur for leg in legs)
    labor_cost = sum(leg.labor_cost_eur for leg in legs) + start_labor
    service_min = sum(leg.service_minutes for leg in legs) + start_service_min
    driving_min = sum(leg.driving_minutes for leg in legs)

    return RouteSummary(
        order=list(order),
        distance_km=sum(leg.distance_km for leg in legs),
        driving_minutes=driving_min,
        service_minutes=service_min,
        total_minutes=driving_min + service_min,
        fuel_liters=sum(leg.fuel_liters for leg in legs),
        fuel_cost_eur=fuel_cost,
        labor_cost_eur=labor_cost,
        total_cost_eur=fuel_cost + labor_cost,
        legs=legs,
    )


def arc_cost_matrix(
    matrix: TravelMatrix,
    service_minutes: list[float],
    params: CostParameters,
    mode: OptimizationMode,
) -> list[list[int]]:
    """Ganzzahlige Kostenmatrix für OR-Tools.

    TIME       -> Fahrzeit in Sekunden
    DISTANCE   -> Distanz in Metern
    TOTAL_COST -> Gesamtkosten des Abschnitts in Zehntel-Cent (1 € = 1000)
    """
    n = matrix.size
    costs: list[list[int]] = [[0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            if not matrix.reachable[i][j]:
                costs[i][j] = UNREACHABLE_COST
            elif mode is OptimizationMode.TIME:
                costs[i][j] = int(matrix.duration_s[i][j])
            elif mode is OptimizationMode.DISTANCE:
                costs[i][j] = int(matrix.distance_m[i][j])
            else:
                leg = compute_leg(matrix, service_minutes, params, i, j)
                costs[i][j] = round(leg.total_cost_eur * 1000)
    return costs


def route_objective(order: list[int], costs: list[list[int]]) -> int:
    return sum(costs[a][b] for a, b in zip(order, order[1:], strict=False))


def unreachable_legs(order: list[int], matrix: TravelMatrix) -> list[tuple[int, int]]:
    return [(a, b) for a, b in zip(order, order[1:], strict=False) if not matrix.reachable[a][b]]


def _pct(saving: float, base: float) -> float:
    return (saving / base * 100.0) if base > 0 else 0.0


def _r(value: float, digits: int = 4) -> float:
    rounded = round(value, digits)
    return 0.0 if rounded == 0 else rounded  # vermeidet -0.0


def compute_savings(original: RouteSummary, optimized: RouteSummary) -> Savings:
    d_drive = original.driving_minutes - optimized.driving_minutes
    d_total = original.total_minutes - optimized.total_minutes
    d_km = original.distance_km - optimized.distance_km
    d_cost = original.total_cost_eur - optimized.total_cost_eur
    return Savings(
        driving_minutes=_r(d_drive),
        driving_percent=_r(_pct(d_drive, original.driving_minutes)),
        total_minutes=_r(d_total),
        total_percent=_r(_pct(d_total, original.total_minutes)),
        distance_km=_r(d_km),
        distance_percent=_r(_pct(d_km, original.distance_km)),
        fuel_liters=_r(original.fuel_liters - optimized.fuel_liters),
        fuel_cost_eur=_r(original.fuel_cost_eur - optimized.fuel_cost_eur),
        labor_cost_eur=_r(original.labor_cost_eur - optimized.labor_cost_eur),
        total_cost_eur=_r(d_cost),
        total_cost_percent=_r(_pct(d_cost, original.total_cost_eur)),
    )
