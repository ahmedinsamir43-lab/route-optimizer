"""Unit-Tests für Kostenformeln, Matrix-Parsing, Solver, Polyline und Maps-Links."""

from __future__ import annotations

import itertools
import random
from urllib.parse import parse_qs, urlparse

import pytest

from app.costs import (
    UNREACHABLE_COST,
    CostParameters,
    TravelMatrix,
    arc_cost_matrix,
    compute_leg,
    compute_savings,
    route_objective,
    summarize_route,
)
from app.google_routes import parse_duration, parse_matrix, select_leg_routes
from app.maps_links import build_maps_urls
from app.models import OptimizationMode, Stop
from app.optimizer import solve_open_tsp
from app.polyline import decode_polyline

PARAMS = CostParameters(
    fuel_consumption_l_per_100km=7.5, fuel_price_eur_per_l=1.75, hourly_wage_eur=25.0
)


def _matrix(dist: list[list[int]], dur: list[list[int]]) -> TravelMatrix:
    n = len(dist)
    return TravelMatrix(dist, dur, [[True] * n for _ in range(n)])


def test_leg_formulas_match_specification() -> None:
    # 12,4 km, 15 min Fahrt, 10 min Aufenthalt am Ziel
    m = _matrix([[0, 12_400], [12_400, 0]], [[0, 900], [900, 0]])
    leg = compute_leg(m, [0, 10], PARAMS, 0, 1)
    assert leg.total_minutes == pytest.approx(25.0)
    assert leg.fuel_liters == pytest.approx(12.4 * 0.075)
    assert leg.fuel_cost_eur == pytest.approx(12.4 * 0.075 * 1.75)
    assert leg.labor_cost_eur == pytest.approx(1500 / 3600 * 25.0)
    assert leg.total_cost_eur == pytest.approx(leg.fuel_cost_eur + leg.labor_cost_eur)


def test_route_summary_includes_start_service_time_once() -> None:
    m = _matrix(
        [[0, 1000, 2000], [1000, 0, 1000], [2000, 1000, 0]],
        [[0, 60, 120], [60, 0, 60], [120, 60, 0]],
    )
    s = summarize_route([0, 1, 2], m, [20, 15, 0], PARAMS)
    assert s.driving_minutes == pytest.approx(2.0)
    assert s.service_minutes == pytest.approx(35.0)
    assert s.total_minutes == pytest.approx(37.0)
    assert s.labor_cost_eur == pytest.approx(37 / 60 * 25)
    assert s.distance_km == pytest.approx(2.0)


def test_arc_costs_per_mode() -> None:
    m = _matrix([[0, 5000], [4000, 0]], [[0, 300], [400, 0]])
    m.reachable[1][0] = False
    assert arc_cost_matrix(m, [0, 0], PARAMS, OptimizationMode.TIME)[0][1] == 300
    assert arc_cost_matrix(m, [0, 0], PARAMS, OptimizationMode.DISTANCE)[0][1] == 5000
    cost = arc_cost_matrix(m, [0, 0], PARAMS, OptimizationMode.TOTAL_COST)
    expected_eur = 5 * 0.075 * 1.75 + 300 / 3600 * 25
    assert cost[0][1] == round(expected_eur * 1000)  # Zehntel-Cent
    assert cost[1][0] == UNREACHABLE_COST


def test_savings_and_percentages() -> None:
    m = _matrix(
        [[0, 1000, 3000], [1000, 0, 2000], [3000, 2000, 0]],
        [[0, 60, 180], [60, 0, 120], [180, 120, 0]],
    )
    a = summarize_route([0, 2, 1], m, [0, 0, 0], PARAMS)  # 3 km + 2 km
    b = summarize_route([0, 1, 2], m, [0, 0, 0], PARAMS)  # 1 km + 2 km
    s = compute_savings(a, b)
    assert s.distance_km == pytest.approx(2.0)
    assert s.distance_percent == pytest.approx(40.0)
    assert s.fuel_liters == pytest.approx(2 * 0.075)
    assert s.total_cost_eur == pytest.approx(a.total_cost_eur - b.total_cost_eur, abs=1e-4)
    zero = compute_savings(b, b)
    assert zero.total_cost_eur == 0.0 and zero.driving_percent == 0.0


def test_parse_matrix_handles_omitted_default_fields() -> None:
    elements = [
        {
            "destinationIndex": 1,
            "distanceMeters": 1500,
            "duration": "120s",
            "condition": "ROUTE_EXISTS",
            "status": {},
        },
        {"originIndex": 1, "duration": "0s", "condition": "ROUTE_EXISTS"},  # 1 -> 0, 0 m
        {"condition": "ROUTE_EXISTS"},  # 0 -> 0
        {"originIndex": 1, "destinationIndex": 1, "condition": "ROUTE_EXISTS"},
    ]
    m = parse_matrix(elements, 2)
    assert m.distance_m[0][1] == 1500 and m.duration_s[0][1] == 120
    assert m.distance_m[1][0] == 0 and m.reachable[1][0]


def test_parse_matrix_marks_missing_routes_unreachable() -> None:
    elements = [
        {"destinationIndex": 1, "condition": "ROUTE_NOT_FOUND"},
        {"originIndex": 1, "status": {"code": 5, "message": "NOT_FOUND"}},
    ]
    m = parse_matrix(elements, 2)
    assert not m.reachable[0][1] and not m.reachable[1][0]


@pytest.mark.parametrize(("raw", "seconds"), [("754s", 754), ("12.6s", 13), (None, 0), ("", 0)])
def test_parse_duration(raw: str | None, seconds: int) -> None:
    assert parse_duration(raw) == seconds


def _brute_force(costs: list[list[int]]) -> int:
    n = len(costs)
    best = None
    for perm in itertools.permutations(range(1, n - 1)):
        value = route_objective([0, *perm, n - 1], costs)
        best = value if best is None else min(best, value)
    assert best is not None
    return best


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_solver_matches_brute_force_on_asymmetric_instances(seed: int) -> None:
    rng = random.Random(seed)
    n = 8
    costs = [[0 if i == j else rng.randint(1, 1000) for j in range(n)] for i in range(n)]
    order = solve_open_tsp(costs, time_limit_s=1.0)
    assert order[0] == 0 and order[-1] == n - 1
    assert sorted(order) == list(range(n))
    assert route_objective(order, costs) == _brute_force(costs)


def test_solver_trivial_cases_keep_order() -> None:
    assert solve_open_tsp([[0, 1], [1, 0]]) == [0, 1]
    assert solve_open_tsp([[0, 1, 1], [1, 0, 1], [1, 1, 0]]) == [0, 1, 2]


def test_solver_avoids_unreachable_arcs() -> None:
    big = UNREACHABLE_COST
    costs = [
        [0, 1, big, 9],
        [1, 0, 1, big],
        [big, 1, 0, 1],
        [9, big, 1, 0],
    ]
    assert solve_open_tsp(costs, time_limit_s=0.5) == [0, 1, 2, 3]


def test_decode_polyline_reference_example() -> None:
    # Referenzbeispiel aus der Google-Dokumentation zum Polyline-Algorithmus
    points = decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert [(p.lat, p.lng) for p in points] == [
        (38.5, -120.2),
        (40.7, -120.95),
        (43.252, -126.453),
    ]
    assert decode_polyline("") == []


def test_select_leg_routes_prefers_fuel_efficient() -> None:
    routes = [
        {
            "routeLabels": ["DEFAULT_ROUTE"],
            "distanceMeters": 1000,
            "duration": "60s",
            "polyline": {"encodedPolyline": "_p~iF~ps|U"},
            "legs": [
                {
                    "startLocation": {"latLng": {"latitude": 1, "longitude": 2}},
                    "endLocation": {"latLng": {"latitude": 3, "longitude": 4}},
                }
            ],
        },
        {
            "routeLabels": ["DEFAULT_ROUTE_ALTERNATE"],
            "distanceMeters": 1200,
            "duration": "70s",
            "polyline": {"encodedPolyline": "_ulLnnqC"},
        },
        {
            "routeLabels": ["FUEL_EFFICIENT"],
            "distanceMeters": 900,
            "duration": "80s",
            "polyline": {"encodedPolyline": "_mqNvxq`@"},
            "travelAdvisory": {"fuelConsumptionMicroliters": "65000"},
        },
    ]
    leg = select_leg_routes(routes)
    assert leg.alternative_kind == "FUEL_EFFICIENT"
    assert leg.alternative_distance_m == 900
    assert leg.alternative_fuel_microliters == 65000
    assert leg.start is not None and leg.start.lat == 1
    assert leg.end is not None and leg.end.lng == 4

    same = select_leg_routes([routes[0], {**routes[0], "routeLabels": ["FUEL_EFFICIENT"]}])
    assert same.alternative_kind == "NONE"


def test_maps_urls_split_long_tours() -> None:
    stops = [Stop(address=f"Ort {i}") for i in range(23)]
    urls = build_maps_urls(stops)
    assert len(urls) == 3  # 22 Abschnitte, je Link höchstens 10
    first = parse_qs(urlparse(urls[0]).query)
    assert first["origin"] == ["Ort 0"] and first["destination"] == ["Ort 10"]
    assert first["waypoints"] == ["|".join(f"Ort {i}" for i in range(1, 10))]
    last = parse_qs(urlparse(urls[-1]).query)
    assert last["origin"] == ["Ort 20"] and last["destination"] == ["Ort 22"]


def test_maps_urls_include_place_ids() -> None:
    stops = [
        Stop(address="A", place_id="pa"),
        Stop(address="B", place_id="pb"),
        Stop(address="C", place_id="pc"),
    ]
    q = parse_qs(urlparse(build_maps_urls(stops)[0]).query)
    assert q["origin_place_id"] == ["pa"]
    assert q["waypoint_place_ids"] == ["pb"]
    assert q["destination_place_id"] == ["pc"]
    assert q["travelmode"] == ["driving"]


def test_polyline_roundtrip_with_test_encoder() -> None:
    from tests.test_api import encode_polyline

    points = [(48.78, 9.0), (48.81, 9.2055), (48.7801, 9.411)]
    decoded = decode_polyline(encode_polyline(points))
    assert [(p.lat, p.lng) for p in decoded] == points
