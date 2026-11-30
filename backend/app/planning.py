"""Reihenfolgeplanung mit zeitlichen Restriktionen.

Verfahren (iterative zeitabhängige Optimierung):
1. Zeitplan der aktuellen Reihenfolge simulieren -> geschätzte Abfahrtszeit je Knoten.
2. Fahrzeiten jeder Kante zur geschätzten Abfahrtszeit ihres Ausgangsknotens bewerten
   (Verkehrsganglinie) und das Modell mit Zeitfenstern, Pausen und Schichtgrenze lösen.
3. Neue Reihenfolge exakt simulieren und bewerten; wiederholen, bis sich die Reihenfolge
   nicht mehr ändert (höchstens MAX_ITERATIONS).
Bewertet wird lexikografisch: Zeitfensterverletzungen, Verspätung, Schichtüberschreitung,
dann der Zielwert des gewählten Modus. Die Eingabereihenfolge ist stets Kandidat; das
Ergebnis ist daher nie schlechter als die Eingabe.

Der Löser bildet die Lenkzeitregel konservativ über die Gesamtzeit ab (Bedien- und
Wartezeiten zählen mit). Maßgeblich für die Ausgabe ist die exakte Simulation, die
Pausen nur nach Lenkzeit einplant.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .costs import UNREACHABLE_COST, CostParameters, TravelMatrix, compute_leg
from .models import (
    Leg,
    OptimizationMode,
    RouteSummary,
    ScheduleBreak,
    ScheduleStop,
    Stop,
    TimePlan,
)
from .optimizer import solve_open_tsp, solve_with_time
from .timeplan import Schedule, TimeConfig, simulate, time_dependent_transits

MAX_ITERATIONS = 3


def summarize_schedule(
    schedule: Schedule,
    matrix: TravelMatrix,
    params: CostParameters,
    stops: list[Stop],
) -> RouteSummary:
    """Kennzahlen einer Tour auf Basis des exakten Zeitplans.

    Personalkosten: bezahlte Zeit = Schichtdauer ohne Ruhepausen (Pausen sind nach § 2
    Abs. 1 ArbZG keine Arbeitszeit); Wartezeit beim Kunden ist bezahlte Zeit.
    """
    wage = params.hourly_wage_eur
    legs: list[Leg] = []
    stop_by_node = {s.node: s for s in schedule.stops}
    for leg in schedule.legs:
        base = compute_leg(matrix, [0.0] * matrix.size, params, leg.from_node, leg.to_node)
        target = stop_by_node[leg.to_node]
        service_min = stops[leg.to_node].service_time_minutes
        driving_min = leg.driving_s / 60
        paid_min = driving_min + service_min + target.wait_s / 60
        labor = paid_min / 60 * wage
        legs.append(
            Leg(
                from_index=leg.from_node,
                to_index=leg.to_node,
                distance_km=base.distance_km,
                driving_minutes=driving_min,
                service_minutes=service_min,
                total_minutes=paid_min,
                fuel_liters=base.fuel_liters,
                fuel_cost_eur=base.fuel_cost_eur,
                labor_cost_eur=labor,
                total_cost_eur=base.fuel_cost_eur + labor,
            )
        )
    fuel_cost = sum(leg.fuel_cost_eur for leg in legs)
    labor_cost = schedule.paid_s / 3600 * wage
    order = schedule.order
    timeplan = TimePlan(
        start=schedule.start,
        end=schedule.end,
        stops=[
            ScheduleStop(
                position=pos + 1,
                input_index=s.node,
                arrival=s.arrival,
                service_start=s.service_start,
                departure=s.departure,
                wait_minutes=s.wait_s / 60,
                late_minutes=s.late_s / 60,
                window_start=stops[s.node].time_window_start,
                window_end=stops[s.node].time_window_end,
            )
            for pos, s in enumerate(schedule.stops)
        ],
        breaks=[
            ScheduleBreak(
                after_position=b.after_position + 1, start=b.start, minutes=b.duration_s / 60
            )
            for b in schedule.breaks
        ],
        driving_minutes=schedule.driving_s / 60,
        waiting_minutes=schedule.waiting_s / 60,
        break_minutes=schedule.break_s / 60,
        service_minutes=schedule.service_s / 60,
        shift_minutes=schedule.shift_s / 60,
        window_violations=schedule.window_violations,
        late_minutes=schedule.late_s / 60,
        shift_exceeded=schedule.shift_exceeded,
        driving_limit_exceeded=schedule.driving_limit_exceeded,
    )
    return RouteSummary(
        order=list(order),
        distance_km=sum(leg.distance_km for leg in legs),
        driving_minutes=schedule.driving_s / 60,
        service_minutes=schedule.service_s / 60,
        waiting_minutes=schedule.waiting_s / 60,
        break_minutes=schedule.break_s / 60,
        total_minutes=schedule.shift_s / 60,
        fuel_liters=sum(leg.fuel_liters for leg in legs),
        fuel_cost_eur=fuel_cost,
        labor_cost_eur=labor_cost,
        total_cost_eur=fuel_cost + labor_cost,
        legs=legs,
        timeplan=timeplan,
    )


def score(summary: RouteSummary, mode: OptimizationMode) -> tuple[float, ...]:
    """Lexikografische Bewertung: Zulässigkeit vor Zielwert."""
    plan = summary.timeplan
    assert plan is not None
    if mode is OptimizationMode.TIME:
        objective = summary.total_minutes
    elif mode is OptimizationMode.DISTANCE:
        objective = summary.distance_km
    else:
        objective = summary.total_cost_eur
    return (
        float(plan.window_violations),
        round(plan.late_minutes, 3),
        1.0 if plan.shift_exceeded else 0.0,
        round(objective, 6),
    )


def _arc_costs(
    matrix: TravelMatrix,
    transits: list[list[int]],
    service_minutes: list[float],
    params: CostParameters,
    mode: OptimizationMode,
) -> list[list[int]]:
    """Kantenkosten wie in costs.arc_cost_matrix, Fahrzeiten jedoch zeitabhängig."""
    n = matrix.size
    out = [[0] * n for _ in range(n)]
    for i in range(n):
        service_i = round(service_minutes[i] * 60)
        for j in range(n):
            if i == j:
                continue
            if not matrix.reachable[i][j]:
                out[i][j] = UNREACHABLE_COST
                continue
            driving_s = transits[i][j] - service_i
            if mode is OptimizationMode.TIME:
                out[i][j] = driving_s
            elif mode is OptimizationMode.DISTANCE:
                out[i][j] = matrix.distance_m[i][j]
            else:
                km = matrix.distance_m[i][j] / 1000
                fuel = km * params.fuel_consumption_l_per_100km / 100 * params.fuel_price_eur_per_l
                labor = (driving_s + service_minutes[j] * 60) / 3600 * params.hourly_wage_eur
                out[i][j] = round((fuel + labor) * 1000)
    return out


def _slack_cost(mode: OptimizationMode, params: CostParameters) -> int:
    """Kosten je Sekunde Warte-/Pausenzeit in der Einheit des Optimierungsziels."""
    if mode is OptimizationMode.TIME:
        return 1
    if mode is OptimizationMode.TOTAL_COST:
        return max(0, round(params.hourly_wage_eur / 3600 * 1000))
    return 0


@dataclass
class PlanResult:
    order: list[int]
    summary: RouteSummary
    notes: list[str] = field(default_factory=list)


def plan_route(
    matrix: TravelMatrix,
    stops: list[Stop],
    params: CostParameters,
    mode: OptimizationMode,
    config: TimeConfig,
    solve: Callable[..., list[int] | None] = solve_with_time,
) -> tuple[PlanResult, PlanResult]:
    """Liefert (Originalreihenfolge, optimierte Reihenfolge) mit exaktem Zeitplan."""
    n = matrix.size
    service = [s.service_time_minutes for s in stops]
    service_s = [round(m * 60) for m in service]

    def evaluate(order: list[int]) -> PlanResult:
        schedule = simulate(order, matrix.duration_s, service, config)
        return PlanResult(order, summarize_schedule(schedule, matrix, params, stops))

    original = evaluate(list(range(n)))
    best = original
    windows = [(w.start, w.end) for w in config.windows]
    breaks = (config.drive_limit_s, config.break_s) if config.breaks_enabled else None
    slack = _slack_cost(mode, params)
    notes: list[str] = []

    current = list(range(n))
    iterations = MAX_ITERATIONS if config.profile is not None else 1
    for _ in range(iterations):
        schedule = simulate(current, matrix.duration_s, service, config)
        departures = {s.node: s.departure for s in schedule.stops}
        transits = time_dependent_transits(matrix.duration_s, service, config, departures)
        costs = _arc_costs(matrix, transits, service, params, mode)
        attempts = [
            {"breaks": breaks, "relax": False},
            {"breaks": None, "relax": False},  # Pausen nur in der Simulation (exakt)
            {"breaks": None, "relax": True},  # Ersatzmodell: minimale Verletzung
        ]
        candidate = None
        for attempt in attempts:
            candidate = solve(
                costs,
                transits,
                windows,
                service_s,
                slack_cost=slack,
                max_shift_s=config.max_shift_s,
                breaks=attempt["breaks"],
                relax=attempt["relax"],
            )
            if candidate is not None:
                break
        if candidate is None:
            candidate = solve_open_tsp(costs)
        result = evaluate(candidate)
        if score(result.summary, mode) < score(best.summary, mode):
            best = result
        if candidate == current:
            break
        current = candidate

    plan = best.summary.timeplan
    assert plan is not None
    if plan.window_violations:
        notes.append(
            f"Zeitfenster bei {plan.window_violations} Stopp(s) nicht einhaltbar "
            f"(insgesamt {round(plan.late_minutes)} min zu spät). Bitte Zeitfenster, "
            "Startzeit oder Stopps prüfen."
        )
    if plan.shift_exceeded:
        notes.append(
            f"Die maximale Schichtlänge wird überschritten (Tour: {round(plan.shift_minutes)} min)."
        )
    if plan.driving_limit_exceeded:
        notes.append("Die tägliche Lenkzeit von 9 h (Art. 6 VO (EG) 561/2006) wird überschritten.")
    best.notes = notes
    return original, best
