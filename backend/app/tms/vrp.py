"""Automatische Tagesplanung: Zuordnung offener Aufträge zu Fahrzeugen (VRP).

Modell: Vehicle Routing Problem mit Kapazitäten (Gewicht, Palettenstellplätze), harten
Lieferzeitfenstern, heterogener Flotte (typabhängige Geschwindigkeit und Kostensätze),
Fixkosten je eingesetztem Fahrzeug und maximaler Einsatzdauer (Toth/Vigo 2014, Kap. 1
und 5). Gelöst mit dem Routing-Löser von OR-Tools (Guided Local Search). Aufträge, die
nicht zulässig einplanbar sind, werden über Disjunktionen mit hoher Strafe ausgelassen
und mit Begründung zurückgegeben.

Die Reihenfolge innerhalb jeder Tour wird anschließend mit dem bestehenden
Routenoptimierer (``tms.planning.plan_tour`` mit Zeitfenstern) bestimmt; erst dort werden
Lenkzeitunterbrechungen exakt eingeplant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from .config import TmsConfig
from .domain import Depot, Driver, Order, Vehicle
from .geo import haversine_km

DROP_PENALTY = 10_000_000  # Cent; deutlich über jeder Tourkostendifferenz
DEPOT_LOADING_S = 30 * 60
MAX_SHIFT_S = 10 * 3600  # Höchstarbeitszeit je Tag (§ 3 ArbZG, 10 h bei Ausgleich)


@dataclass
class Resource:
    vehicle: Vehicle
    driver: Driver
    earliest: datetime
    latest: datetime


@dataclass
class VrpResult:
    routes: list[tuple[Resource, list[Order], datetime]]  # Ressource, Reihenfolge, Abfahrt
    dropped: list[tuple[Order, str]]


def solve_vrp(
    depot: Depot,
    orders: list[Order],
    resources: list[Resource],
    origin: datetime,
    config: TmsConfig,
    time_limit_s: float = 3.0,
) -> VrpResult:
    if not orders or not resources:
        reason = "Kein verfügbares Fahrzeug mit Fahrer" if orders else ""
        return VrpResult([], [(o, reason) for o in orders])
    points = [(depot.location.lat, depot.location.lng)] + [
        (o.delivery.lat, o.delivery.lng) for o in orders
    ]
    n = len(points)
    km = [
        [
            haversine_km(*points[i], *points[j]) * config.detour_factor if i != j else 0.0
            for j in range(n)
        ]
        for i in range(n)
    ]
    service = [DEPOT_LOADING_S] + [round(o.unloading_minutes * 60) for o in orders]
    m = len(resources)
    manager = pywrapcp.RoutingIndexManager(n, m, 0)
    routing = pywrapcp.RoutingModel(manager)

    transit_callbacks = []
    for r in resources:
        vt = r.vehicle.type
        speed = vt.avg_speed_kmh

        def transit(i: int, j: int, speed: float = speed) -> int:
            a, b = manager.IndexToNode(i), manager.IndexToNode(j)
            return service[a] + round(km[a][b] / speed * 3600)

        per_km = (
            vt.consumption_l_per_100km / 100 * config.fuel_price_eur_per_l
            + vt.cost_per_km_eur
            + vt.toll_eur_per_km
        )
        per_s = config.hourly_wage_eur / 3600

        def cost(
            i: int, j: int, per_km: float = per_km, speed: float = speed, per_s: float = per_s
        ) -> int:
            a, b = manager.IndexToNode(i), manager.IndexToNode(j)
            seconds = km[a][b] / speed * 3600
            return round((km[a][b] * per_km + seconds * per_s) * 100)

        t_idx = routing.RegisterTransitCallback(transit)
        c_idx = routing.RegisterTransitCallback(cost)
        transit_callbacks.append(t_idx)
        v = len(transit_callbacks) - 1
        routing.SetArcCostEvaluatorOfVehicle(c_idx, v)
        routing.SetFixedCostOfVehicle(round(vt.fixed_cost_per_day_eur * 100), v)

    horizon = 30 * 3600
    routing.AddDimensionWithVehicleTransits(transit_callbacks, horizon, horizon, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    def demand(values: list[int]) -> int:
        def cb(i: int) -> int:
            return values[manager.IndexToNode(i)]

        return routing.RegisterUnaryTransitCallback(cb)

    weights = [0] + [round(o.weight_kg) for o in orders]
    pallets = [0] + [o.pallets for o in orders]
    routing.AddDimensionWithVehicleCapacity(
        demand(weights), 0, [r.vehicle.type.payload_kg for r in resources], True, "Weight"
    )
    routing.AddDimensionWithVehicleCapacity(
        demand(pallets), 0, [r.vehicle.type.pallets for r in resources], True, "Pallets"
    )

    def sec(dt: datetime) -> int:
        return max(0, round((dt - origin).total_seconds()))

    for k, order in enumerate(orders, start=1):
        index = manager.NodeToIndex(k)
        start, end = sec(order.delivery_window.start), sec(order.delivery_window.end)
        if end <= 0:
            end = 0
        time_dim.CumulVar(index).SetRange(min(start, end), end)
        bonus = {"urgent": 3, "high": 2}.get(order.priority.value, 1)
        routing.AddDisjunction([index], DROP_PENALTY * bonus)
    for v, r in enumerate(resources):
        lo, hi = sec(r.earliest), sec(r.latest)
        time_dim.CumulVar(routing.Start(v)).SetRange(lo, max(lo, hi))
        time_dim.CumulVar(routing.End(v)).SetMax(max(lo, hi) + 3600)
        time_dim.SetSpanUpperBoundForVehicle(MAX_SHIFT_S, v)
        routing.AddVariableMinimizedByFinalizer(time_dim.CumulVar(routing.Start(v)))

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.FromMilliseconds(int(time_limit_s * 1000))
    solution = routing.SolveWithParameters(params)
    if solution is None:
        return VrpResult([], [(o, "Keine zulässige Lösung gefunden") for o in orders])

    routes: list[tuple[Resource, list[Order], datetime]] = []
    served: set[int] = set()
    for v, r in enumerate(resources):
        index = routing.Start(v)
        start_s = solution.Value(time_dim.CumulVar(index))
        seq: list[Order] = []
        index = solution.Value(routing.NextVar(index))
        while not routing.IsEnd(index):
            node = manager.IndexToNode(index)
            seq.append(orders[node - 1])
            served.add(node)
            index = solution.Value(routing.NextVar(index))
        if seq:
            routes.append((r, seq, origin + timedelta(seconds=start_s)))
    dropped = [
        (o, _reason(o, resources, origin)) for k, o in enumerate(orders, 1) if k not in served
    ]
    return VrpResult(routes, dropped)


def _reason(order: Order, resources: list[Resource], origin: datetime) -> str:
    if all(
        order.pallets > r.vehicle.type.pallets or order.weight_kg > r.vehicle.type.payload_kg
        for r in resources
    ):
        return "Kein verfügbares Fahrzeug mit ausreichender Kapazität"
    if all(order.delivery_window.end <= r.earliest for r in resources):
        return "Lieferzeitfenster vor frühestmöglicher Abfahrt"
    return "Keine freie Kapazität bzw. Einsatzzeit innerhalb der Zeitfenster"
