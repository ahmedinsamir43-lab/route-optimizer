"""Reihenfolgeoptimierung als Hamiltonpfad mit festem Start und festem Ziel (OR-Tools).

Formal handelt es sich um ein offenes, asymmetrisches Traveling-Salesman-Problem: Der erste
Stopp der Eingabeliste ist Startpunkt, der letzte Stopp Zielpunkt; nur die Zwischenstopps
werden permutiert. Die Asymmetrie (c_ij != c_ji) entsteht durch Einbahnstraßen, Abbiege-
beschränkungen und verkehrsabhängige Fahrzeiten.
"""

from __future__ import annotations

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
