"""Tourenplanung im TMS über den bestehenden Optimierungskern.

Keine eigene Reihenfolgeoptimierung:

- ohne Zeitfenster: ``app.optimizer.solve_open_tsp`` auf der Kostenmatrix aus
  ``app.costs.arc_cost_matrix``,
- mit harten Zeitfenstern: ``app.planning.plan_route`` (OR-Tools mit Zeitdimension,
  Pausenmodell und Ersatzmodell bei Unlösbarkeit), exakt wie im interaktiven Optimierer,
- Zeitplan inklusive Lenkzeitunterbrechungen: ``app.timeplan.simulate``,
- Kennzahlen: ``app.planning.summarize_schedule``.

Ergänzt werden nur TMS-spezifische Kostenarten (Maut, Fahrzeugkosten) und die Abbildung
auf das Domänenmodell. Die Reisematrix wird ohne Anbieterabfrage aus der Großkreisdistanz
mal Umwegfaktor und einer typabhängigen Durchschnittsgeschwindigkeit geschätzt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..costs import CostParameters, TravelMatrix, arc_cost_matrix
from ..models import OptimizationMode, RouteSummary, Stop
from ..optimizer import solve_open_tsp
from ..planning import plan_route, summarize_schedule
from ..timeplan import Schedule, TimeConfig, Window, simulate
from .config import TmsConfig
from .domain import (
    CostBreakdown,
    Location,
    Order,
    PlannedBreak,
    TimeWindow,
    Tour,
    TourExecution,
    TourStatus,
    TourStop,
    VehicleType,
)
from .geo import haversine_km

# Die Disposition plant die Fahrtunterbrechung mit Puffer vor Erreichen der zulässigen 4,5 h
# Lenkzeit (Art. 7 VO (EG) Nr. 561/2006): Verkehrsbedingte Verzögerungen verlängern die
# tatsächliche Lenkzeit, ohne dass die Pause dadurch zu spät liegt.
PLAN_DRIVE_LIMIT_MINUTES = 240
# ebenso die Ruhepause nach § 4 ArbZG (höchstens 6 h Arbeit am Stück, Laden und Entladen
# eingeschlossen); die 45-min-Fahrtunterbrechung erfüllt zugleich die Ruhepause
PLAN_WORK_LIMIT_MINUTES = 315


@dataclass(frozen=True)
class PlanStop:
    location: Location
    service_minutes: float
    kind: str
    order_id: str | None = None
    window: TimeWindow | None = None


@dataclass
class TourPlan:
    order: list[int]
    stops: list[TourStop]
    breaks: list[PlannedBreak]
    summary: RouteSummary
    reference: RouteSummary
    planned_cost: CostBreakdown
    reference_cost: CostBreakdown
    notes: list[str] = field(default_factory=list)
    vehicle_fixed_eur: float = 0.0  # streckenunabhängige Fahrzeugkosten je Einsatztag

    @property
    def window_violations(self) -> int:
        plan = self.summary.timeplan
        return plan.window_violations if plan else 0

    def to_tour(
        self,
        tour_id: str,
        number: str,
        status: TourStatus,
        depot_id: str,
        driver_id: str | None,
        vehicle_id: str | None,
        orders: list[Order],
        simulated: bool = True,
    ) -> Tour:
        s = self.summary
        return Tour(
            id=tour_id,
            number=number,
            status=status,
            depot_id=depot_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            stops=self.stops,
            breaks=self.breaks,
            planned_start=self.stops[0].planned_arrival,
            planned_end=self.stops[-1].planned_departure,
            distance_km=round(s.distance_km, 2),
            drive_minutes=round(s.driving_minutes, 1),
            service_minutes=round(s.service_minutes, 1),
            reference_distance_km=round(self.reference.distance_km, 2),
            reference_drive_minutes=round(self.reference.driving_minutes, 1),
            reference_cost=self.reference_cost,
            planned_cost=self.planned_cost,
            vehicle_fixed_eur=self.vehicle_fixed_eur,
            revenue_eur=round(sum(o.price_eur for o in orders), 2),
            load_weight_kg=sum(o.weight_kg for o in orders),
            load_pallets=sum(o.pallets for o in orders),
            load_volume_m3=round(sum(o.volume_m3 for o in orders), 2),
            simulated=simulated,
            window_violations_planned=self.window_violations,
            # Betrieb: Ist-Zustand ausschließlich aus Rückmeldungen (Fahrer-App/Telematik)
            execution=TourExecution(mode="simulated" if simulated else "reported"),
        )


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


def road_km(a: Location, b: Location, config: TmsConfig) -> float:
    return haversine_km(a.lat, a.lng, b.lat, b.lng) * config.detour_factor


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


def _windows(points: list[PlanStop], start: datetime) -> list[Window]:
    out = []
    for p in points:
        if p.window is None:
            out.append(Window(None, None))
            continue
        out.append(
            Window(
                round((p.window.start - start).total_seconds()),
                round((p.window.end - start).total_seconds()),
            )
        )
    return out


def plan_tour(
    points: list[PlanStop],
    vehicle: VehicleType,
    start: datetime,
    config: TmsConfig,
    mode: OptimizationMode = OptimizationMode.TOTAL_COST,
    time_limit_s: float | None = None,
    *,
    use_windows: bool = False,
    keep_order: bool = False,
    max_shift_minutes: float | None = 600,
) -> TourPlan:
    """Plant eine Tour mit festem Start (Index 0) und festem Ziel (letzter Index).

    use_windows  harte Lieferzeitfenster der Stopps berücksichtigen (bestehender
                 Optimierer mit Zeitdimension); sonst reine Reihenfolgeoptimierung
    keep_order   Reihenfolge der Eingabe übernehmen (nur Zeitplan berechnen)
    """
    matrix = estimate_matrix(points, vehicle, config)
    service = [p.service_minutes for p in points]
    params = CostParameters(
        fuel_consumption_l_per_100km=vehicle.consumption_l_per_100km,
        fuel_price_eur_per_l=config.fuel_price_eur_per_l,
        hourly_wage_eur=config.hourly_wage_eur,
    )
    stop_models = [
        Stop(address=p.location.address or p.location.name, service_time_minutes=p.service_minutes)
        for p in points
    ]
    windows = _windows(points, start) if use_windows else [Window(None, None)] * len(points)
    time_config = TimeConfig(
        start=start,
        windows=windows,
        drive_limit_s=PLAN_DRIVE_LIMIT_MINUTES * 60,
        work_limit_s=PLAN_WORK_LIMIT_MINUTES * 60,
        max_shift_s=None if max_shift_minutes is None else round(max_shift_minutes * 60),
    )
    reference_order = list(range(len(points)))
    notes: list[str] = []
    if keep_order or len(points) <= 3:
        order = reference_order
    elif use_windows and any(w.active for w in windows):
        _, best = plan_route(matrix, stop_models, params, mode, time_config)
        order, notes = best.order, best.notes
    else:
        costs = arc_cost_matrix(matrix, service, params, mode)
        order = solve_open_tsp(costs, time_limit_s=time_limit_s)

    ref_schedule = simulate(reference_order, matrix.duration_s, service, time_config)
    reference = summarize_schedule(ref_schedule, matrix, params, stop_models)
    schedule: Schedule = simulate(order, matrix.duration_s, service, time_config)
    summary = summarize_schedule(schedule, matrix, params, stop_models)

    stops: list[TourStop] = []
    for seq, timing in enumerate(schedule.stops):
        p = points[timing.node]
        prev = schedule.stops[seq - 1].node if seq > 0 else None
        stops.append(
            TourStop(
                id=p.order_id or p.kind,
                sequence=seq,
                kind=p.kind,
                order_id=p.order_id,
                location=p.location,
                planned_arrival=timing.arrival,
                planned_service_start=timing.service_start,
                planned_departure=timing.departure,
                service_minutes=p.service_minutes,
                window=p.window,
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
    if not notes and summary.timeplan and summary.timeplan.window_violations:
        notes.append(
            f"Zeitfenster bei {summary.timeplan.window_violations} Stopp(s) nicht einhaltbar."
        )
    return TourPlan(
        order=order,
        stops=stops,
        breaks=breaks,
        summary=summary,
        reference=reference,
        planned_cost=cost_breakdown(summary, vehicle),
        reference_cost=cost_breakdown(reference, vehicle),
        notes=notes,
        vehicle_fixed_eur=vehicle.fixed_cost_per_day_eur,
    )


def minutes(delta: timedelta) -> float:
    return delta.total_seconds() / 60
