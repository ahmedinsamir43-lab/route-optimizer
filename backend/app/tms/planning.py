"""Tourenplanung im TMS über den bestehenden Optimierungskern.

Keine eigene Optimierungslogik: Reihenfolge (``app.optimizer.solve_open_tsp`` auf der
Kostenmatrix aus ``app.costs.arc_cost_matrix``), Zeitplan inklusive Lenkzeitunter-
brechungen (``app.timeplan.simulate``) und Kennzahlen (``app.planning.summarize_schedule``)
stammen unverändert aus dem Routenoptimierer. Ergänzt werden nur TMS-spezifische
Kostenarten (Maut, Fahrzeugkosten) und die Abbildung auf das Domänenmodell.

Ohne Google-Abfragen (Demo- und Offlinebetrieb) wird die Reisematrix aus der
Großkreisdistanz mal Umwegfaktor und einer typabhängigen Durchschnittsgeschwindigkeit
geschätzt; diese Werte sind als Schätzung gekennzeichnet.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ..costs import CostParameters, TravelMatrix, arc_cost_matrix
from ..models import OptimizationMode, RouteSummary, Stop
from ..optimizer import solve_open_tsp
from ..planning import summarize_schedule
from ..timeplan import Schedule, TimeConfig, Window, simulate
from .config import TmsConfig
from .domain import CostBreakdown, Location, PlannedBreak, TourStop, VehicleType
from .geo import haversine_km


@dataclass(frozen=True)
class PlanStop:
    location: Location
    service_minutes: float
    kind: str
    order_id: str | None = None


@dataclass
class TourPlan:
    order: list[int]
    stops: list[TourStop]
    breaks: list[PlannedBreak]
    summary: RouteSummary
    reference: RouteSummary
    planned_cost: CostBreakdown
    reference_cost: CostBreakdown


def estimate_matrix(
    points: list[PlanStop], vehicle: VehicleType, config: TmsConfig
) -> TravelMatrix:
    n = len(points)
    dist = [[0] * n for _ in range(n)]
    dur = [[0] * n for _ in range(n)]
    for i, a in enumerate(points):
        for j, b in enumerate(points):
            if i == j:
                continue
            km = (
                haversine_km(a.location.lat, a.location.lng, b.location.lat, b.location.lng)
                * config.detour_factor
            )
            dist[i][j] = round(km * 1000)
            dur[i][j] = round(km / vehicle.avg_speed_kmh * 3600)
    return TravelMatrix(dist, dur, [[True] * n for _ in range(n)])


def cost_breakdown(summary: RouteSummary, vehicle: VehicleType) -> CostBreakdown:
    km = summary.distance_km
    toll = km * vehicle.toll_eur_per_km
    vehicle_cost = km * vehicle.cost_per_km_eur + vehicle.fixed_cost_per_day_eur
    total = summary.fuel_cost_eur + summary.labor_cost_eur + toll + vehicle_cost
    return CostBreakdown(
        fuel_eur=round(summary.fuel_cost_eur, 2),
        labor_eur=round(summary.labor_cost_eur, 2),
        toll_eur=round(toll, 2),
        vehicle_eur=round(vehicle_cost, 2),
        total_eur=round(total, 2),
    )


def _schedule(
    order: list[int], matrix: TravelMatrix, service: list[float], start: datetime
) -> Schedule:
    config = TimeConfig(start=start, windows=[Window(None, None)] * matrix.size)
    return simulate(order, matrix.duration_s, service, config)


def plan_tour(
    points: list[PlanStop],
    vehicle: VehicleType,
    start: datetime,
    config: TmsConfig,
    mode: OptimizationMode = OptimizationMode.TOTAL_COST,
    time_limit_s: float | None = None,
) -> TourPlan:
    """Plant eine Tour mit festem Start (Index 0) und festem Ziel (letzter Index)."""
    matrix = estimate_matrix(points, vehicle, config)
    service = [p.service_minutes for p in points]
    params = CostParameters(
        fuel_consumption_l_per_100km=vehicle.consumption_l_per_100km,
        fuel_price_eur_per_l=config.fuel_price_eur_per_l,
        hourly_wage_eur=config.hourly_wage_eur,
    )
    stop_models = [
        Stop(address=p.location.address, service_time_minutes=p.service_minutes) for p in points
    ]
    costs = arc_cost_matrix(matrix, service, params, mode)
    order = solve_open_tsp(costs, time_limit_s=time_limit_s)

    reference_order = list(range(len(points)))
    ref_schedule = _schedule(reference_order, matrix, service, start)
    reference = summarize_schedule(ref_schedule, matrix, params, stop_models)
    schedule = _schedule(order, matrix, service, start)
    summary = summarize_schedule(schedule, matrix, params, stop_models)

    stops: list[TourStop] = []
    for seq, timing in enumerate(schedule.stops):
        p = points[timing.node]
        prev = schedule.stops[seq - 1].node if seq > 0 else None
        stops.append(
            TourStop(
                sequence=seq,
                kind=p.kind,
                order_id=p.order_id,
                location=p.location,
                planned_arrival=timing.arrival,
                planned_service_start=timing.service_start,
                planned_departure=timing.departure,
                service_minutes=p.service_minutes,
                distance_from_prev_km=(
                    round(matrix.distance_m[prev][timing.node] / 1000, 2) if prev is not None else 0
                ),
                drive_minutes_from_prev=(
                    round(matrix.duration_s[prev][timing.node] / 60, 1) if prev is not None else 0
                ),
            )
        )
    breaks = [
        PlannedBreak(after_sequence=b.after_position, start=b.start, minutes=b.duration_s / 60)
        for b in schedule.breaks
    ]
    return TourPlan(
        order=order,
        stops=stops,
        breaks=breaks,
        summary=summary,
        reference=reference,
        planned_cost=cost_breakdown(summary, vehicle),
        reference_cost=cost_breakdown(reference, vehicle),
    )


def minutes(delta: timedelta) -> float:
    return delta.total_seconds() / 60
