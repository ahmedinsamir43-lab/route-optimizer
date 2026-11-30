"""Zugriff auf die Google Maps Routes API (computeRouteMatrix, computeRoutes)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from .costs import TravelMatrix
from .models import LatLng, Stop
from .polyline import decode_polyline

MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
AUTOCOMPLETE_URL = "https://places.googleapis.com/v1/places:autocomplete"
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"

MATRIX_FIELD_MASK = "originIndex,destinationIndex,duration,distanceMeters,status,condition"
ROUTES_FIELD_MASK = ",".join(
    [
        "routes.routeLabels",
        "routes.distanceMeters",
        "routes.duration",
        "routes.polyline.encodedPolyline",
        "routes.legs.startLocation",
        "routes.legs.endLocation",
        "routes.travelAdvisory.fuelConsumptionMicroliters",
    ]
)


class GoogleApiError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def rfc3339(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def waypoint(stop: Stop) -> dict[str, Any]:
    if stop.place_id:
        return {"placeId": stop.place_id}
    return {"address": stop.address}


def parse_duration(value: str | None) -> int:
    """Wandelt eine Protobuf-Duration wie ``"754s"`` oder ``"12.5s"`` in Sekunden um."""
    if not value:
        return 0
    return round(float(value.rstrip("s")))


def _error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, list) and payload:
            payload = payload[0]
        return str(payload.get("error", {}).get("message") or response.text)
    except ValueError:
        return response.text


def parse_matrix(elements: list[dict[str, Any]], n: int) -> TravelMatrix:
    """Baut die Matrix aus der Antwort von computeRouteMatrix.

    Felder mit Standardwert (z. B. ``originIndex: 0`` oder ``distanceMeters: 0``) werden
    im JSON der Routes API weggelassen und deshalb mit 0 vorbelegt.
    """
    distance = [[0] * n for _ in range(n)]
    duration = [[0] * n for _ in range(n)]
    reachable = [[i == j for j in range(n)] for i in range(n)]
    for element in elements:
        i = int(element.get("originIndex", 0))
        j = int(element.get("destinationIndex", 0))
        if not (0 <= i < n and 0 <= j < n):
            continue
        status_code = int((element.get("status") or {}).get("code", 0))
        condition = element.get("condition", "ROUTE_EXISTS")
        if i == j:
            continue
        if status_code != 0 or condition != "ROUTE_EXISTS":
            reachable[i][j] = False
            continue
        distance[i][j] = int(element.get("distanceMeters", 0))
        duration[i][j] = parse_duration(element.get("duration"))
        reachable[i][j] = True
    return TravelMatrix(distance_m=distance, duration_s=duration, reachable=reachable)


@dataclass
class LegRoute:
    """Haupt- und Alternativroute für einen Abschnitt zwischen zwei Stopps."""

    primary_polyline: str
    primary_distance_m: int
    primary_duration_s: int
    primary_fuel_microliters: int | None
    alternative_polyline: str
    alternative_distance_m: int
    alternative_duration_s: int
    alternative_fuel_microliters: int | None
    alternative_kind: str  # "FUEL_EFFICIENT", "ALTERNATE" oder "NONE"
    start: LatLng | None
    end: LatLng | None
    path_primary: list[LatLng] = field(default_factory=list)
    path_alternative: list[LatLng] = field(default_factory=list)
    # Nur bei Routen mit Zwischenzielen: Standorte aller Stopps in Fahrtreihenfolge
    stop_locations: list[LatLng | None] = field(default_factory=list)


def _latlng(location: dict[str, Any] | None) -> LatLng | None:
    if not location:
        return None
    ll = location.get("latLng") or {}
    if "latitude" not in ll and "longitude" not in ll:
        return None
    return LatLng(lat=float(ll.get("latitude", 0.0)), lng=float(ll.get("longitude", 0.0)))


def _fuel(route: dict[str, Any]) -> int | None:
    value = (route.get("travelAdvisory") or {}).get("fuelConsumptionMicroliters")
    return int(value) if value is not None else None


def select_leg_routes(routes: list[dict[str, Any]]) -> LegRoute:
    """Wählt Hauptroute (DEFAULT_ROUTE) und spritsparende bzw. alternative Route."""
    if not routes:
        raise GoogleApiError("computeRoutes lieferte keine Route")

    def labels(route: dict[str, Any]) -> list[str]:
        return list(route.get("routeLabels") or [])

    primary = next((r for r in routes if "DEFAULT_ROUTE" in labels(r)), routes[0])
    primary_poly = (primary.get("polyline") or {}).get("encodedPolyline", "")

    def differs(route: dict[str, Any]) -> bool:
        return (route.get("polyline") or {}).get("encodedPolyline", "") != primary_poly

    fuel_efficient = next((r for r in routes if "FUEL_EFFICIENT" in labels(r) and differs(r)), None)
    alternate = next((r for r in routes if r is not primary and differs(r)), None)
    if fuel_efficient is not None:
        alt, kind = fuel_efficient, "FUEL_EFFICIENT"
    elif alternate is not None:
        alt, kind = alternate, "ALTERNATE"
    else:
        alt, kind = primary, "NONE"
    alt_poly = (alt.get("polyline") or {}).get("encodedPolyline", "")

    legs = primary.get("legs") or [{}]
    return LegRoute(
        primary_polyline=primary_poly,
        primary_distance_m=int(primary.get("distanceMeters", 0)),
        primary_duration_s=parse_duration(primary.get("duration")),
        primary_fuel_microliters=_fuel(primary),
        alternative_polyline=alt_poly,
        alternative_distance_m=int(alt.get("distanceMeters", 0)),
        alternative_duration_s=parse_duration(alt.get("duration")),
        alternative_fuel_microliters=_fuel(alt),
        alternative_kind=kind,
        start=_latlng(legs[0].get("startLocation")),
        end=_latlng(legs[-1].get("endLocation")),
        path_primary=decode_polyline(primary_poly),
        path_alternative=decode_polyline(alt_poly),
    )


class RoutesClient:
    """Dünner asynchroner Client für die Routes API."""

    def __init__(
        self,
        api_key: str,
        http: httpx.AsyncClient | None = None,
        language: str = "de",
        region: str = "de",
    ) -> None:
        if not api_key:
            raise GoogleApiError("GOOGLE_MAPS_API_KEY ist nicht gesetzt (siehe .env.example)")
        self._key = api_key
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._language = language
        self._region = region

    async def aclose(self) -> None:
        await self._http.aclose()

    def _headers(self, field_mask: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self._key,
            "X-Goog-FieldMask": field_mask,
        }

    async def compute_matrix(
        self,
        stops: list[Stop],
        traffic_aware: bool = True,
        departure_time: datetime | None = None,
    ) -> TravelMatrix:
        """Matrix aller Stopps. Abrechnung je Element (Anzahl Start- x Zielpunkte).

        traffic_aware=False: Fahrzeiten ohne Verkehrslage, SKU-Stufe Essentials.
        traffic_aware=True:  Live-Verkehr zur aktuellen Abfahrtszeit, SKU-Stufe Pro.
        """
        points = [{"waypoint": waypoint(s)} for s in stops]
        body = {
            "origins": points,
            "destinations": points,
            "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_AWARE" if traffic_aware else "TRAFFIC_UNAWARE",
            "languageCode": self._language,
            "regionCode": self._region,
            "units": "METRIC",
        }
        if traffic_aware and departure_time is not None:
            body["departureTime"] = rfc3339(departure_time)  # Verkehrsprognose zur Abfahrt
        response = await self._http.post(
            MATRIX_URL, json=body, headers=self._headers(MATRIX_FIELD_MASK)
        )
        if response.status_code != 200:
            raise GoogleApiError(
                f"computeRouteMatrix fehlgeschlagen: {_error_message(response)}",
                response.status_code,
            )
        payload = response.json()
        if isinstance(payload, dict):  # defensiv: einzelnes Objekt statt Array
            payload = [payload]
        return parse_matrix(payload, len(stops))

    def _route_body(self, origin: Stop, destination: Stop, emission_type: str) -> dict[str, Any]:
        return {
            "origin": waypoint(origin),
            "destination": waypoint(destination),
            "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_AWARE_OPTIMAL",
            "computeAlternativeRoutes": True,
            "requestedReferenceRoutes": ["FUEL_EFFICIENT"],
            "extraComputations": ["FUEL_CONSUMPTION"],
            "routeModifiers": {"vehicleInfo": {"emissionType": emission_type}},
            "languageCode": self._language,
            "regionCode": self._region,
            "units": "METRIC",
        }

    async def compute_leg(
        self, origin: Stop, destination: Stop, emission_type: str = "GASOLINE"
    ) -> tuple[LegRoute, bool]:
        """Ruft computeRoutes für einen Abschnitt ab.

        Rückgabe: (Abschnittsrouten, Rückfall verwendet). Lehnt die API die Kombination
        aus Alternativrouten und spritsparender Referenzroute ab (HTTP 400), wird ohne
        Referenzroute erneut angefragt.
        """
        body = self._route_body(origin, destination, emission_type)
        headers = self._headers(ROUTES_FIELD_MASK)
        response = await self._http.post(ROUTES_URL, json=body, headers=headers)
        fallback = False
        if response.status_code == 400:
            fallback = True
            for key in ("requestedReferenceRoutes", "extraComputations", "routeModifiers"):
                body.pop(key, None)
            body["routingPreference"] = "TRAFFIC_AWARE"
            response = await self._http.post(ROUTES_URL, json=body, headers=headers)
        if response.status_code != 200:
            raise GoogleApiError(
                f"computeRoutes fehlgeschlagen: {_error_message(response)}",
                response.status_code,
            )
        return select_leg_routes(response.json().get("routes") or []), fallback

    async def compute_legs(
        self, ordered_stops: list[Stop], emission_type: str = "GASOLINE"
    ) -> list[tuple[LegRoute, bool] | BaseException]:
        """Fragt alle Abschnitte parallel ab; Fehler werden je Abschnitt zurückgegeben.

        Abschnittsweise Abfrage statt einer Anfrage mit Zwischenzielen, weil die Routes
        API Alternativrouten nur für Anfragen ohne Zwischenziele zuverlässig liefert.
        """
        tasks = [
            self.compute_leg(a, b, emission_type)
            for a, b in zip(ordered_stops, ordered_stops[1:], strict=False)
        ]
        return await asyncio.gather(*tasks, return_exceptions=True)

    async def compute_route_single(
        self,
        ordered_stops: list[Stop],
        traffic_aware: bool = False,
        departure_time: datetime | None = None,
    ) -> LegRoute:
        """Eine Detailroute über alle Stopps, ohne Alternativrouten, max. 10 Zwischenziele.

        traffic_aware=False: „Compute Routes Essentials“.
        traffic_aware=True:  Live-Verkehr zur aktuellen Abfahrtszeit, „Compute Routes Pro“.
        """
        if len(ordered_stops) > 12:
            raise GoogleApiError("Kostenlos-Modus: höchstens 10 Zwischenziele je Route")
        body = {
            "origin": waypoint(ordered_stops[0]),
            "destination": waypoint(ordered_stops[-1]),
            "intermediates": [waypoint(s) for s in ordered_stops[1:-1]],
            "travelMode": "DRIVE",
            "routingPreference": "TRAFFIC_AWARE" if traffic_aware else "TRAFFIC_UNAWARE",
            "languageCode": self._language,
            "regionCode": self._region,
            "units": "METRIC",
        }
        if traffic_aware and departure_time is not None:
            body["departureTime"] = rfc3339(departure_time)
        response = await self._http.post(
            ROUTES_URL, json=body, headers=self._headers(ESSENTIALS_ROUTES_FIELD_MASK)
        )
        if response.status_code != 200:
            raise GoogleApiError(
                f"computeRoutes fehlgeschlagen: {_error_message(response)}",
                response.status_code,
            )
        routes = response.json().get("routes") or []
        if not routes:
            raise GoogleApiError("computeRoutes lieferte keine Route")
        return route_from_essentials(routes[0])

    async def autocomplete(
        self, text: str, session_token: str | None = None, region: str = "de"
    ) -> list[dict[str, str]]:
        """Adressvorschläge über Places API (New), serverseitig und damit zählbar."""
        body: dict[str, Any] = {
            "input": text,
            "languageCode": self._language,
            "includedRegionCodes": [region],
        }
        if session_token:
            body["sessionToken"] = session_token
        response = await self._http.post(
            AUTOCOMPLETE_URL,
            json=body,
            headers=self._headers(
                "suggestions.placePrediction.placeId,"
                "suggestions.placePrediction.text.text,"
                "suggestions.placePrediction.structuredFormat"
            ),
        )
        if response.status_code != 200:
            raise GoogleApiError(
                f"Places Autocomplete fehlgeschlagen: {_error_message(response)}",
                response.status_code,
            )
        return parse_autocomplete(response.json())


ESSENTIALS_ROUTES_FIELD_MASK = ",".join(
    [
        "routes.distanceMeters",
        "routes.duration",
        "routes.polyline.encodedPolyline",
        "routes.legs.startLocation",
        "routes.legs.endLocation",
    ]
)


def route_from_essentials(route: dict[str, Any]) -> LegRoute:
    """Wandelt eine Route mit Zwischenzielen in die gemeinsame Darstellung um.

    Die Standorte aller Stopps stehen in den Abschnitten (legs) der Route.
    """
    poly = (route.get("polyline") or {}).get("encodedPolyline", "")
    legs = route.get("legs") or []
    path = decode_polyline(poly)
    stop_locations: list[LatLng | None] = []
    if legs:
        stop_locations = [_latlng(legs[0].get("startLocation"))]
        stop_locations += [_latlng(item.get("endLocation")) for item in legs]
    return LegRoute(
        primary_polyline=poly,
        primary_distance_m=int(route.get("distanceMeters", 0)),
        primary_duration_s=parse_duration(route.get("duration")),
        primary_fuel_microliters=None,
        alternative_polyline=poly,
        alternative_distance_m=int(route.get("distanceMeters", 0)),
        alternative_duration_s=parse_duration(route.get("duration")),
        alternative_fuel_microliters=None,
        alternative_kind="NONE",
        start=_latlng(legs[0].get("startLocation")) if legs else None,
        end=_latlng(legs[-1].get("endLocation")) if legs else None,
        path_primary=path,
        path_alternative=path,
        stop_locations=stop_locations,
    )


def parse_autocomplete(payload: dict[str, Any]) -> list[dict[str, str]]:
    result = []
    for suggestion in payload.get("suggestions") or []:
        prediction = suggestion.get("placePrediction") or {}
        place_id = prediction.get("placeId")
        text = (prediction.get("text") or {}).get("text", "")
        if not place_id or not text:
            continue
        structured = prediction.get("structuredFormat") or {}
        result.append(
            {
                "place_id": place_id,
                "text": text,
                "main": (structured.get("mainText") or {}).get("text", text),
                "secondary": (structured.get("secondaryText") or {}).get("text", ""),
            }
        )
    return result
