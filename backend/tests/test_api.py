"""Endpunkttests für /api/optimize mit simulierter Routes API (httpx.MockTransport)."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

import main
from app.google_routes import AUTOCOMPLETE_URL, MATRIX_URL, ROUTES_URL

# Stopps liegen auf einer Geraden; Adresse "Name@km" kodiert die Position.
ADDRESSES = ["Depot@0", "Kunde C@30", "Kunde A@10", "Kunde D@40", "Kunde B@20", "Ziel@50"]


def _km(address: str) -> float:
    return float(address.split("@")[1])


def _latlng(address: str) -> tuple[float, float]:
    """Fiktive Lage: Stopps entlang einer West-Ost-Linie bei Stuttgart."""
    return 48.78, 9.0 + _km(address) * 0.0137


def encode_polyline(points: list[tuple[float, float]]) -> str:
    """Google-Polyline-Kodierung (Gegenstück zu app.polyline.decode_polyline)."""
    out: list[str] = []
    prev_lat = prev_lng = 0
    for lat, lng in points:
        ilat, ilng = round(lat * 1e5), round(lng * 1e5)
        for delta in (ilat - prev_lat, ilng - prev_lng):
            value = ~(delta << 1) if delta < 0 else delta << 1
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        prev_lat, prev_lng = ilat, ilng
    return "".join(out)


def _point(wp: dict) -> str:
    return wp.get("address") or wp["placeId"]


def make_handler(
    unknown: set[str] | None = None,
    reject_reference_routes: bool = False,
    matrix_status: int = 200,
) -> tuple[Callable[[httpx.Request], httpx.Response], list[dict]]:
    unknown = unknown or set()
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append({"url": str(request.url), "body": body, "headers": dict(request.headers)})
        assert request.headers["X-Goog-Api-Key"] == "test-key"
        assert request.headers["X-Goog-FieldMask"]
        if str(request.url) == MATRIX_URL:
            if matrix_status != 200:
                return httpx.Response(
                    matrix_status, json={"error": {"message": "API key not valid"}}
                )
            origins = [_point(o["waypoint"]) for o in body["origins"]]
            elements = []
            for i, a in enumerate(origins):
                for j, b in enumerate(origins):
                    el: dict = {"condition": "ROUTE_EXISTS", "status": {}}
                    if i:
                        el["originIndex"] = i
                    if j:
                        el["destinationIndex"] = j
                    if a in unknown or b in unknown:
                        if i != j:
                            el = {**el, "condition": "ROUTE_NOT_FOUND"}
                    else:
                        meters = round(abs(_km(a) - _km(b)) * 1000)
                        if meters:
                            el["distanceMeters"] = meters
                        el["duration"] = f"{meters * 60 // 1000}s"  # 60 km/h
                    elements.append(el)
            return httpx.Response(200, json=elements)
        if str(request.url) == AUTOCOMPLETE_URL:
            text = body["input"]
            return httpx.Response(
                200,
                json={
                    "suggestions": [
                        {
                            "placePrediction": {
                                "placeId": f"pid-{i}",
                                "text": {"text": f"{text} {i}, Stuttgart"},
                                "structuredFormat": {
                                    "mainText": {"text": f"{text} {i}"},
                                    "secondaryText": {"text": "Stuttgart"},
                                },
                            }
                        }
                        for i in range(2)
                    ]
                },
            )
        if str(request.url) == ROUTES_URL and "intermediates" in body:
            points = [body["origin"], *body["intermediates"], body["destination"]]
            names = [_point(p) for p in points]
            coords = [_latlng(n) for n in names]
            legs = [
                {
                    "startLocation": {"latLng": {"latitude": a[0], "longitude": a[1]}},
                    "endLocation": {"latLng": {"latitude": b[0], "longitude": b[1]}},
                }
                for a, b in zip(coords, coords[1:], strict=False)
            ]
            meters = sum(
                round(abs(_km(a) - _km(b)) * 1000) for a, b in zip(names, names[1:], strict=False)
            )
            return httpx.Response(
                200,
                json={
                    "routes": [
                        {
                            "distanceMeters": meters,
                            "duration": f"{meters * 60 // 1000}s",
                            "polyline": {"encodedPolyline": encode_polyline(coords)},
                            "legs": legs,
                        }
                    ]
                },
            )
        if str(request.url) == ROUTES_URL:
            if reject_reference_routes and "requestedReferenceRoutes" in body:
                return httpx.Response(400, json={"error": {"message": "not supported"}})
            a, b = _point(body["origin"]), _point(body["destination"])
            meters = round(abs(_km(a) - _km(b)) * 1000)
            (alat, alng), (blat, blng) = _latlng(a), _latlng(b)
            leg = {
                "startLocation": {"latLng": {"latitude": alat, "longitude": alng}},
                "endLocation": {"latLng": {"latitude": blat, "longitude": blng}},
            }
            mid = ((alat + blat) / 2, (alng + blng) / 2)
            primary_poly = encode_polyline([(alat, alng), mid, (blat, blng)])
            alt_poly = encode_polyline([(alat, alng), (mid[0] + 0.03, mid[1]), (blat, blng)])
            routes = [
                {
                    "routeLabels": ["DEFAULT_ROUTE"],
                    "distanceMeters": meters,
                    "duration": f"{meters * 60 // 1000}s",
                    "polyline": {"encodedPolyline": primary_poly},
                    "legs": [leg],
                    "travelAdvisory": {"fuelConsumptionMicroliters": str(meters * 70)},
                },
                {
                    "routeLabels": ["FUEL_EFFICIENT"],
                    "distanceMeters": meters + 500,
                    "duration": f"{meters * 70 // 1000}s",
                    "polyline": {"encodedPolyline": alt_poly},
                    "legs": [leg],
                    "travelAdvisory": {"fuelConsumptionMicroliters": str(meters * 60)},
                },
            ]
            if reject_reference_routes:
                routes[1]["routeLabels"] = ["DEFAULT_ROUTE_ALTERNATE"]
            return httpx.Response(200, json={"routes": routes})
        return httpx.Response(404)

    return handler, calls


def _payload(mode: str = "DISTANCE", addresses: list[str] | None = None) -> dict:
    addresses = addresses or ADDRESSES
    return {
        "stops": [
            {"address": a, "service_time_minutes": 0 if k in (0, len(addresses) - 1) else 15}
            for k, a in enumerate(addresses)
        ],
        "fuel_consumption_l_per_100km": 7.5,
        "fuel_price_eur_per_l": 1.75,
        "hourly_wage_eur": 25.0,
        "mode": mode,
        # Deterministisch: Verkehrsprofil hängt sonst von der Uhrzeit des Testlaufs ab
        "time_profile_enabled": False,
    }


@pytest.mark.parametrize("mode", ["TIME", "DISTANCE", "TOTAL_COST"])
def test_optimize_sorts_stops_along_the_line(client_factory, mode: str) -> None:
    client, calls = client_factory()
    response = client.post("/api/optimize", json=_payload(mode))
    assert response.status_code == 200, response.text
    data = response.json()

    # Optimal: 0, 10, 20, 30, 40, 50 km -> Eingabeindizes 0, 2, 4, 1, 3, 5
    assert data["optimized"]["order"] == [0, 2, 4, 1, 3, 5]
    assert data["optimized"]["distance_km"] == pytest.approx(50.0)
    # Original: 0-30-10-40-20-50 = 30+20+30+20+30 = 130 km
    assert data["original"]["distance_km"] == pytest.approx(130.0)

    s = data["savings"]
    assert s["distance_km"] == pytest.approx(80.0)
    assert s["driving_minutes"] == pytest.approx(80.0)
    assert s["fuel_liters"] == pytest.approx(80 * 0.075)
    assert s["fuel_cost_eur"] == pytest.approx(80 * 0.075 * 1.75, abs=1e-3)
    assert s["labor_cost_eur"] == pytest.approx(80 / 60 * 25, abs=1e-3)
    assert s["total_cost_eur"] == pytest.approx(s["fuel_cost_eur"] + s["labor_cost_eur"], abs=1e-3)
    # Aufenthaltszeiten sind reihenfolgeunabhängig
    assert data["original"]["service_minutes"] == data["optimized"]["service_minutes"] == 60
    assert s["total_minutes"] == pytest.approx(s["driving_minutes"])

    assert [st["address"] for st in data["stops"]][0] == "Depot@0"
    assert all(st["location"] is not None for st in data["stops"])
    assert data["primary_route"]["distance_km"] == pytest.approx(50.0)
    assert data["alternative_route"]["label"] == "Spritsparende Route"
    assert data["alternative_route"]["differs_from_primary"] is True
    assert data["alternative_route"]["fuel_liters_estimate"] == pytest.approx(50_000 * 60 / 1e6)
    assert data["google_maps_urls"][0].startswith("https://www.google.com/maps/dir/?api=1")

    route_calls = [c for c in calls if c["url"] == ROUTES_URL]
    assert len(route_calls) == 5  # ein Aufruf je Abschnitt
    body = route_calls[0]["body"]
    assert body["computeAlternativeRoutes"] is True
    assert body["requestedReferenceRoutes"] == ["FUEL_EFFICIENT"]
    assert body["routeModifiers"]["vehicleInfo"]["emissionType"] == "GASOLINE"


def test_fallback_when_reference_routes_are_rejected(client_factory) -> None:
    client, _ = client_factory(reject_reference_routes=True)
    response = client.post("/api/optimize", json=_payload())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["alternative_route"]["label"] == "Alternativroute"
    assert any("Referenzroute" in w for w in data["warnings"])


def test_unknown_address_returns_422(client_factory) -> None:
    client, _ = client_factory(unknown={"Nirgendwo@99"})
    response = client.post(
        "/api/optimize", json=_payload(addresses=["Depot@0", "Nirgendwo@99", "Ziel@50"])
    )
    assert response.status_code == 422
    assert "Nirgendwo@99" in response.json()["detail"]


def test_google_error_returns_502(client_factory) -> None:
    client, _ = client_factory(matrix_status=403)
    response = client.post("/api/optimize", json=_payload())
    assert response.status_code == 502
    assert "API key not valid" in response.json()["detail"]


def test_validation_rejects_single_stop(client_factory) -> None:
    client, _ = client_factory()
    payload = _payload()
    payload["stops"] = payload["stops"][:1]
    assert client.post("/api/optimize", json=payload).status_code == 422


def test_missing_api_key_returns_500(monkeypatch) -> None:
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    with TestClient(main.app) as client:
        response = client.post("/api/optimize", json=_payload())
    assert response.status_code == 500
    assert "GOOGLE_MAPS_API_KEY" in response.json()["detail"]
