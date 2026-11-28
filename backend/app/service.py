"""Ablaufsteuerung der Optimierung: Matrix -> Vorher-Berechnung -> OR-Tools -> Detailrouten."""

from __future__ import annotations

import asyncio

from .config import Settings
from .costs import (
    CostParameters,
    TravelMatrix,
    arc_cost_matrix,
    compute_savings,
    summarize_route,
    unreachable_legs,
)
from .google_routes import GoogleApiError, LegRoute, RoutesClient
from .maps_links import build_maps_urls
from .models import (
    LatLng,
    OptimizeRequest,
    OptimizeResponse,
    OrderedStop,
    RouteGeometry,
    Stop,
)
from .optimizer import solve_open_tsp
from .usage import MATRIX, MATRIX_TRAFFIC, ROUTES, ROUTES_TRAFFIC, UsageGuard

TRAFFIC_EXHAUSTED = (
    "Das kostenfreie Monatskontingent für Live-Verkehr ist ausgeschöpft; "
    "{what} wurde ohne aktuelle Verkehrslage berechnet."
)


def _reserve_with_traffic(
    usage: UsageGuard,
    settings: Settings,
    traffic_kind: str,
    plain_kind: str,
    amount: int,
) -> bool:
    """Reserviert bevorzugt das Live-Verkehr-Kontingent, sonst die Reserve ohne Verkehr.

    Rückgabe: True, wenn mit Live-Verkehr gerechnet werden darf. Ist auch die Reserve
    ausgeschöpft, löst usage.reserve HTTP 429 aus.
    """
    if settings.live_traffic and usage.try_reserve(traffic_kind, amount):
        return True
    usage.reserve(plain_kind, amount)
    return False


class OptimizationError(ValueError):
    """Fachlicher Fehler (z. B. Adresse nicht auffindbar), wird als HTTP 422 gemeldet."""


def _unresolvable_stops(matrix: TravelMatrix) -> list[int]:
    """Stopps ohne jede Verbindung von oder zu anderen Stopps (meist: Adresse unbekannt)."""
    n = matrix.size
    result = []
    for k in range(n):
        outgoing = any(matrix.reachable[k][j] for j in range(n) if j != k)
        incoming = any(matrix.reachable[i][k] for i in range(n) if i != k)
        if not outgoing and not incoming:
            result.append(k)
    return result


def _describe(stops: list[Stop], legs: list[tuple[int, int]]) -> str:
    return "; ".join(f"„{stops[a].address}“ → „{stops[b].address}“" for a, b in legs)


def _assemble_geometry(
    leg_results: list[tuple[LegRoute, bool] | BaseException],
    ordered: list[Stop],
) -> tuple[RouteGeometry | None, RouteGeometry | None, list[LatLng | None], list[str]]:
    warnings: list[str] = []
    locations: list[LatLng | None] = [None] * len(ordered)
    primary_path: list[LatLng] = []
    alt_path: list[LatLng] = []
    p_dist = p_dur = a_dist = a_dur = 0
    p_fuel: float | None = 0.0
    a_fuel: float | None = 0.0
    kinds: set[str] = set()
    ok = 0
    used_fallback = False

    for k, result in enumerate(leg_results):
        if isinstance(result, BaseException):
            warnings.append(
                f"Detailroute für Abschnitt {k + 1} („{ordered[k].address}“ → "
                f"„{ordered[k + 1].address}“) nicht verfügbar: {result}"
            )
            continue
        leg, fallback = result
        used_fallback |= fallback
        ok += 1
        locations[k] = locations[k] or leg.start
        locations[k + 1] = leg.end
        primary_path.extend(leg.path_primary)
        alt_path.extend(leg.path_alternative)
        p_dist += leg.primary_distance_m
        p_dur += leg.primary_duration_s
        a_dist += leg.alternative_distance_m
        a_dur += leg.alternative_duration_s
        kinds.add(leg.alternative_kind)
        p_fuel = (
            None
            if p_fuel is None or leg.primary_fuel_microliters is None
            else (p_fuel + leg.primary_fuel_microliters / 1e6)
        )
        a_fuel = (
            None
            if a_fuel is None or leg.alternative_fuel_microliters is None
            else (a_fuel + leg.alternative_fuel_microliters / 1e6)
        )

    if used_fallback:
        warnings.append(
            "Die Routes API hat die spritsparende Referenzroute abgelehnt; als Alternative "
            "wird die nächstbeste Alternativroute angezeigt."
        )
    if ok == 0:
        return None, None, locations, warnings

    primary = RouteGeometry(
        label="Optimierte Hauptroute",
        distance_km=p_dist / 1000,
        driving_minutes=p_dur / 60,
        fuel_liters_estimate=p_fuel,
        path=primary_path,
    )
    differs = kinds - {"NONE"} != set()
    if "FUEL_EFFICIENT" in kinds:
        label = "Spritsparende Route"
    elif "ALTERNATE" in kinds:
        label = "Alternativroute"
    else:
        label = "Keine abweichende Alternative"
    alternative = RouteGeometry(
        label=label,
        distance_km=a_dist / 1000,
        driving_minutes=a_dur / 60,
        fuel_liters_estimate=a_fuel,
        path=alt_path,
        differs_from_primary=differs,
    )
    return primary, alternative, locations, warnings


def _single_route_geometry(leg: LegRoute, n: int) -> tuple[RouteGeometry, list[LatLng | None]]:
    primary = RouteGeometry(
        label="Optimierte Hauptroute",
        distance_km=leg.primary_distance_m / 1000,
        driving_minutes=leg.primary_duration_s / 60,
        path=leg.path_primary,
    )
    locations = list(leg.stop_locations[:n]) + [None] * max(0, n - len(leg.stop_locations))
    return primary, locations


async def optimize(
    request: OptimizeRequest,
    client: RoutesClient,
    settings: Settings,
    usage: UsageGuard,
) -> OptimizeResponse:
    stops = request.stops
    n = len(stops)
    if n > settings.max_stops:
        raise OptimizationError(
            f"Höchstens {settings.max_stops} Stopps je Tour"
            + (" im Kostenlos-Modus." if settings.free else ".")
        )
    service = [s.service_time_minutes for s in stops]
    params = CostParameters(
        fuel_consumption_l_per_100km=request.fuel_consumption_l_per_100km,
        fuel_price_eur_per_l=request.fuel_price_eur_per_l,
        hourly_wage_eur=request.hourly_wage_eur,
    )

    # 1) Distanz- und Fahrzeitmatrix (Geokodierung der Adressen erfolgt in der Routes API)
    warnings: list[str] = []
    # Abrechnung je Element: Start- x Zielpunkte
    matrix_traffic = _reserve_with_traffic(usage, settings, MATRIX_TRAFFIC, MATRIX, n * n)
    if settings.live_traffic and not matrix_traffic:
        warnings.append(TRAFFIC_EXHAUSTED.format(what="Die Reihenfolge"))
    matrix = await client.compute_matrix(stops, traffic_aware=matrix_traffic)
    unresolved = _unresolvable_stops(matrix)
    if unresolved:
        names = ", ".join(f"„{stops[k].address}“" for k in unresolved)
        raise OptimizationError(f"Adresse(n) nicht gefunden oder nicht erreichbar: {names}")

    # 2) Vorher-Berechnung für die Eingabereihenfolge
    original_order = list(range(n))
    blocked = unreachable_legs(original_order, matrix)
    if blocked:
        raise OptimizationError(
            "Keine Straßenverbindung in der Originalreihenfolge: " + _describe(stops, blocked)
        )
    original = summarize_route(original_order, matrix, service, params)

    # 3) Optimierung (rechenintensiv, daher außerhalb der Ereignisschleife)
    costs = arc_cost_matrix(matrix, service, params, request.mode)
    order = await asyncio.to_thread(solve_open_tsp, costs)
    blocked = unreachable_legs(order, matrix)
    if blocked:
        raise OptimizationError(
            "Keine befahrbare Reihenfolge gefunden: " + _describe(stops, blocked)
        )
    optimized = summarize_route(order, matrix, service, params)
    savings = compute_savings(original, optimized)

    # 4) Detailroute(n) für die optimierte Reihenfolge
    ordered = [stops[i] for i in order]
    alternative: RouteGeometry | None = None
    if settings.free:
        # Eine Anfrage mit Zwischenzielen, ohne Alternativen (Pro mit Verkehr / Essentials)
        route_traffic = _reserve_with_traffic(usage, settings, ROUTES_TRAFFIC, ROUTES, 1)
        if settings.live_traffic and not route_traffic and matrix_traffic:
            warnings.append(TRAFFIC_EXHAUSTED.format(what="Die Kartenroute"))
        try:
            leg = await client.compute_route_single(ordered, traffic_aware=route_traffic)
            primary, locations = _single_route_geometry(leg, n)
        except GoogleApiError as exc:
            primary, locations = None, [None] * n
            warnings.append(f"Detailroute für die Karte nicht verfügbar: {exc}")
    else:
        # Je Abschnitt eine Anfrage inkl. spritsparender bzw. alternativer Route
        usage.try_reserve(ROUTES_TRAFFIC, n - 1)
        leg_results = await client.compute_legs(ordered, request.emission_type.value)
        primary, alternative, locations, leg_warnings = _assemble_geometry(leg_results, ordered)
        warnings.extend(leg_warnings)

    urls = build_maps_urls(ordered)
    if len(urls) > 1:
        warnings.append(
            f"Die Tour wurde für Google Maps in {len(urls)} aufeinanderfolgende Links geteilt, "
            "da je Link nur eine begrenzte Zahl an Zwischenzielen möglich ist."
        )

    return OptimizeResponse(
        mode=request.mode,
        original=original,
        optimized=optimized,
        savings=savings,
        stops=[
            OrderedStop(
                position=pos + 1,
                input_index=idx,
                address=stops[idx].address,
                service_time_minutes=stops[idx].service_time_minutes,
                location=locations[pos],
            )
            for pos, idx in enumerate(order)
        ],
        primary_route=primary,
        alternative_route=alternative,
        google_maps_urls=urls,
        traffic_aware=matrix_traffic,
        warnings=warnings,
    )
