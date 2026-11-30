"""Reihenfolgeoptimierung als Hamiltonpfad mit festem Start und festem Ziel (OR-Tools).

Formal handelt es sich um ein offenes, asymmetrisches Traveling-Salesman-Problem: Der erste
Stopp der Eingabeliste ist Startpunkt, der letzte Stopp Zielpunkt; nur die Zwischenstopps
werden permutiert. Die Asymmetrie (c_ij != c_ji) entsteht durch Einbahnstraßen, Abbiege-
beschränkungen und verkehrsabhängige Fahrzeiten.
"""

from __future__ import annotations

import math

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from .costs import route_objective


def solve_open_tsp(costs: list[list[int]], time_limit_s: float | None = None) -> list[int]:
    """Liefert die Besuchsreihenfolge (Knotenindizes) von Knoten 0 bis Knoten n-1."""
    n = len(costs)
    if n <= 3:
        # Bei höchstens einem Zwischenstopp existiert genau eine zulässige Reihenfolge.
        return list(range(n))

    start, end = 0, n - 1
    manager = pywrapcp.RoutingIndexManager(n, 1, [start], [end])
    routing = pywrapcp.RoutingModel(manager)

    def transit(from_index: int, to_index: int) -> int:
        return costs[manager.IndexToNode(from_index)][manager.IndexToNode(to_index)]

    callback = routing.RegisterTransitCallback(transit)
    routing.SetArcCostEvaluatorOfAllVehicles(callback)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    # Guided Local Search terminiert nur über ein Zeitlimit; bei <= 25 Knoten genügen
    # wenige Sekunden, um in der Praxis das Optimum zu erreichen.
    limit = time_limit_s if time_limit_s is not None else min(5.0, 1.0 + 0.15 * n)
    params.time_limit.FromMilliseconds(int(limit * 1000))

    solution = routing.SolveWithParameters(params)
    if solution is None:
        return list(range(n))

    order: list[int] = []
    index = routing.Start(0)
    while not routing.IsEnd(index):
        order.append(manager.IndexToNode(index))
        index = solution.Value(routing.NextVar(index))
    order.append(manager.IndexToNode(index))

    # Absicherung: Die optimierte Reihenfolge darf nie schlechter als die Eingabe sein.
    identity = list(range(n))
    if route_objective(order, costs) > route_objective(identity, costs):
        return identity
    return order


# Strafgewicht je Sekunde Überschreitung im Ersatzmodell (nur, wenn harte Zeitfenster oder
# die Schichtgrenze nicht einhaltbar sind): groß gegenüber allen regulären Kostenanteilen.
RELAXATION_PENALTY = 10_000


def solve_with_time(
    costs: list[list[int]],
    transit_s: list[list[int]],
    windows: list[tuple[int | None, int | None]],
    service_s: list[int],
    *,
    slack_cost: int = 0,
    max_shift_s: int | None = None,
    breaks: tuple[int, int] | None = None,
    relax: bool = False,
    horizon_s: int = 36 * 3600,
    time_limit_s: float | None = None,
) -> list[int] | None:
    """Offener Hamiltonpfad mit Zeitdimension (fester Start 0, festes Ziel n-1).

    costs      Kantenkosten des Optimierungsziels (ganzzahlig)
    transit_s  Bedienzeit am Ausgangsknoten + Fahrzeit je Kante (Sekunden)
    windows    harte Zeitfenster je Knoten in Sekunden relativ zum Tourstart
    slack_cost Kosten je Sekunde Warte- und Pausenzeit (Schlupf der Zeitdimension)
    breaks     (max. Lenkzeit ohne Unterbrechung, Pausendauer) in Sekunden
    relax      Ersatzmodell: Fensterende und Schichtgrenze als stark bestrafte weiche
               Grenzen, falls das harte Modell unlösbar ist

    Rückgabe: Reihenfolge der Knoten oder None, wenn keine Lösung gefunden wurde.
    """
    n = len(costs)
    if n <= 3:
        return list(range(n))
    manager = pywrapcp.RoutingIndexManager(n, 1, [0], [n - 1])
    routing = pywrapcp.RoutingModel(manager)

    def arc_cost(i: int, j: int) -> int:
        return costs[manager.IndexToNode(i)][manager.IndexToNode(j)]

    def transit(i: int, j: int) -> int:
        return transit_s[manager.IndexToNode(i)][manager.IndexToNode(j)]

    routing.SetArcCostEvaluatorOfAllVehicles(routing.RegisterTransitCallback(arc_cost))
    time_cb = routing.RegisterTransitCallback(transit)
    routing.AddDimension(time_cb, horizon_s, horizon_s, True, "Time")
    time_dim = routing.GetDimensionOrDie("Time")
    if slack_cost > 0:
        time_dim.SetSlackCostCoefficientForAllVehicles(slack_cost)

    for node, (start, end) in enumerate(windows):
        if node == 0:
            continue  # Startzeit ist fest (Kumulwert 0)
        index = routing.End(0) if node == n - 1 else manager.NodeToIndex(node)
        cumul = time_dim.CumulVar(index)
        if start is not None:
            cumul.SetMin(max(0, min(start, horizon_s)))  # früher: warten (immer zulässig)
        if end is not None:
            if relax:
                time_dim.SetCumulVarSoftUpperBound(index, max(0, end), RELAXATION_PENALTY)
            else:
                if end < 0:
                    return None
                cumul.SetMax(min(end, horizon_s))

    if max_shift_s is not None:
        end_index = routing.End(0)
        if relax:
            time_dim.SetCumulVarSoftUpperBound(end_index, max_shift_s, RELAXATION_PENALTY)
        else:
            time_dim.CumulVar(end_index).SetMax(max_shift_s)

    if breaks is not None:
        limit_s, break_s = breaks
        estimate = sum(transit_s[i][i + 1] for i in range(n - 1))
        count = max(1, min(6, math.ceil(estimate / limit_s)))
        solver = routing.solver()
        node_visit_transit = [
            service_s[manager.IndexToNode(index)] for index in range(routing.Size())
        ]
        intervals = [
            solver.FixedDurationIntervalVar(0, horizon_s, break_s, True, f"Pause {k}")
            for k in range(count)
        ]
        time_dim.SetBreakIntervalsOfVehicle(intervals, 0, node_visit_transit)
        time_dim.SetBreakDistanceDurationOfVehicle(limit_s, break_s, 0)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    limit = time_limit_s if time_limit_s is not None else min(4.0, 1.0 + 0.12 * n)
    params.time_limit.FromMilliseconds(int(limit * 1000))

    solution = routing.SolveWithParameters(params)
    if solution is None:
        return None
    order: list[int] = []
    index = routing.Start(0)
    while not routing.IsEnd(index):
        order.append(manager.IndexToNode(index))
        index = solution.Value(routing.NextVar(index))
    order.append(manager.IndexToNode(index))
    return order
