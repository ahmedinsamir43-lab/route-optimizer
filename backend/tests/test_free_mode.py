"""Kostenlos-Modus: nur Essentials-SKUs, Monatsgrenzen, Adressvorschläge über das Backend."""

from __future__ import annotations

import pytest

from app.config import load_settings
from app.google_routes import AUTOCOMPLETE_URL, MATRIX_URL, ROUTES_URL
from app.usage import MemoryUsageStore, UsageGuard, current_day, current_month
from tests.test_api import ADDRESSES, _payload


@pytest.fixture(autouse=True)
def _free_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COST_MODE", "free")


def test_free_mode_uses_live_traffic_within_pro_quota(client_factory) -> None:
    """Standard: Live-Verkehr (Pro-SKU), eine Matrix- und eine Routenanfrage."""
    client, calls = client_factory()
    response = client.post("/api/optimize", json=_payload())
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["optimized"]["order"] == [0, 2, 4, 1, 3, 5]
    assert data["savings"]["distance_km"] == pytest.approx(80.0)

    matrix_calls = [c for c in calls if c["url"] == MATRIX_URL]
    route_calls = [c for c in calls if c["url"] == ROUTES_URL]
    assert len(matrix_calls) == 1 and len(route_calls) == 1
    assert matrix_calls[0]["body"]["routingPreference"] == "TRAFFIC_AWARE"
    body = route_calls[0]["body"]
    assert body["routingPreference"] == "TRAFFIC_AWARE"
    assert len(body["intermediates"]) == 4
    for key in (
        "computeAlternativeRoutes",
        "requestedReferenceRoutes",
        "extraComputations",
        "routeModifiers",
    ):
        assert key not in body
    # Kostenpflichtige Zusatzfelder werden nicht angefordert
    mask = route_calls[0]["headers"]["x-goog-fieldmask"]
    assert "fuelConsumption" not in mask and "routeLabels" not in mask

    assert data["traffic_aware"] is True
    assert data["warnings"] == []
    assert data["alternative_route"] is None
    assert data["primary_route"]["distance_km"] == pytest.approx(50.0)
    assert [s["location"] is not None for s in data["stops"]] == [True] * 6
    # Standorte folgen der optimierten Reihenfolge
    lngs = [s["location"]["lng"] for s in data["stops"]]
    assert lngs == sorted(lngs)


def test_free_mode_limits_stops(client_factory) -> None:
    client, calls = client_factory()
    addresses = [f"Ort {i}@{i}" for i in range(13)]
    response = client.post("/api/optimize", json=_payload(addresses=addresses))
    assert response.status_code == 422
    assert "12 Stopps" in response.json()["detail"]
    assert calls == []


def test_traffic_quota_falls_back_to_essentials(client_factory, monkeypatch) -> None:
    """Ist das Live-Verkehr-Kontingent verbraucht, wird ohne Verkehr weitergerechnet."""
    monkeypatch.setenv("FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH", "40")  # 36 je Optimierung
    client, calls = client_factory()
    first = client.post("/api/optimize", json=_payload()).json()
    assert first["traffic_aware"] is True
    calls.clear()
    second = client.post("/api/optimize", json=_payload())
    assert second.status_code == 200
    data = second.json()
    assert data["traffic_aware"] is False
    assert any("Live-Verkehr" in w for w in data["warnings"])
    matrix_call = next(c for c in calls if c["url"] == MATRIX_URL)
    assert matrix_call["body"]["routingPreference"] == "TRAFFIC_UNAWARE"
    # Route hat noch eigenes Live-Kontingent
    route_call = next(c for c in calls if c["url"] == ROUTES_URL)
    assert route_call["body"]["routingPreference"] == "TRAFFIC_AWARE"
    usage = client.get("/api/health").json()["usage"]
    assert usage["matrix_traffic_elements"] == {"used": 36, "limit": 40}
    assert usage["matrix_elements"]["used"] == 36
    assert usage["routes_traffic"]["used"] == 2


def test_live_traffic_can_be_disabled(client_factory, monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRAFFIC", "false")
    client, calls = client_factory()
    data = client.post("/api/optimize", json=_payload()).json()
    assert data["traffic_aware"] is False and data["warnings"] == []
    prefs = {c["body"]["routingPreference"] for c in calls if c["url"] in (MATRIX_URL, ROUTES_URL)}
    assert prefs == {"TRAFFIC_UNAWARE"}
    assert client.get("/api/health").json()["live_traffic"] is False


def test_monthly_matrix_budget_blocks_before_google_call(client_factory, monkeypatch) -> None:
    # Beide Kontingente erschöpfbar: Live 40, Reserve 40 -> dritte Optimierung gesperrt
    monkeypatch.setenv("FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH", "40")
    monkeypatch.setenv("FREE_MATRIX_ELEMENTS_PER_MONTH", "40")
    client, calls = client_factory()
    assert client.post("/api/optimize", json=_payload()).status_code == 200
    assert client.post("/api/optimize", json=_payload()).status_code == 200
    calls.clear()
    blocked = client.post("/api/optimize", json=_payload())
    assert blocked.status_code == 429
    assert "Freikontingent" in blocked.json()["detail"]
    assert calls == []  # keine Anfrage an Google

    health = client.get("/api/health").json()
    assert health["cost_mode"] == "free"
    assert health["max_stops"] == 12
    assert health["usage"]["matrix_traffic_elements"] == {"used": 36, "limit": 40}
    assert health["usage"]["matrix_elements"] == {"used": 36, "limit": 40}
    assert health["usage"]["routes_traffic"]["used"] == 2


def test_autocomplete_via_backend_is_counted(client_factory, monkeypatch) -> None:
    monkeypatch.setenv("FREE_AUTOCOMPLETE_PER_MONTH", "2")
    client, calls = client_factory()
    first = client.post("/api/places/autocomplete", json={"input": "Haupt", "session_token": "abc"})
    assert first.status_code == 200
    suggestions = first.json()["suggestions"]
    assert suggestions[0] == {
        "place_id": "pid-0",
        "text": "Haupt 0, Stuttgart",
        "main": "Haupt 0",
        "secondary": "Stuttgart",
    }
    assert calls[0]["url"] == AUTOCOMPLETE_URL
    assert calls[0]["body"]["sessionToken"] == "abc"
    assert client.post("/api/places/autocomplete", json={"input": "Haupt"}).status_code == 200
    assert client.post("/api/places/autocomplete", json={"input": "Haupt"}).status_code == 429
    assert len(calls) == 2


def test_autocomplete_requires_password(client_factory, monkeypatch) -> None:
    monkeypatch.setenv("APP_PASSWORD", "geheim")
    client, calls = client_factory()
    assert client.post("/api/places/autocomplete", json={"input": "Haupt"}).status_code == 401
    ok = client.post(
        "/api/places/autocomplete", json={"input": "Haupt"}, headers={"X-App-Password": "geheim"}
    )
    assert ok.status_code == 200
    assert len(calls) == 1


def test_autocomplete_rejects_short_input(client_factory) -> None:
    client, calls = client_factory()
    assert client.post("/api/places/autocomplete", json={"input": "ab"}).status_code == 422
    assert calls == []


def test_usage_store_books_all_periods_or_none() -> None:
    store = MemoryUsageStore()
    month, day = current_month(), current_day()
    assert store.reserve([(month, 10), (day, 6)], "routes", 5) is None
    # Tagesgrenze würde überschritten: nichts wird gebucht, Tag wird gemeldet
    assert store.reserve([(month, 10), (day, 6)], "routes", 2) == day
    assert store.snapshot(month)["routes"] == 5 and store.snapshot(day)["routes"] == 5
    assert store.reserve([(month, 10), (day, 6)], "routes", 1) is None
    assert store.reserve([("1999-01", 6)], "routes", 6) is None  # eigener Zeitraum


def test_daily_cap_limits_public_usage(client_factory, monkeypatch) -> None:
    """Tagesgrenze: 5 % von 400 = 20 Elemente; Live-Verkehr greift daher erst gar nicht,
    die Reserve (5 % von 800 = 40) trägt genau eine Optimierung mit 6 Stopps (36)."""
    monkeypatch.setenv("DAILY_FRACTION", "0.05")
    monkeypatch.setenv("FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH", "400")
    monkeypatch.setenv("FREE_MATRIX_ELEMENTS_PER_MONTH", "800")
    client, calls = client_factory()
    first = client.post("/api/optimize", json=_payload())
    assert first.status_code == 200
    assert first.json()["traffic_aware"] is False  # Live-Tageskontingent (20) < 36
    calls.clear()
    blocked = client.post("/api/optimize", json=_payload())
    assert blocked.status_code == 429
    assert "heutige Kontingent" in blocked.json()["detail"]
    assert calls == []
    usage = client.get("/api/health").json()["usage"]
    assert usage["matrix_elements"]["today"] == 36
    assert usage["matrix_elements"]["today_limit"] == 40
    assert usage["matrix_traffic_elements"]["today_limit"] == 20


def test_daily_cap_default_fraction(monkeypatch) -> None:
    monkeypatch.delenv("DAILY_FRACTION")
    guard = UsageGuard(load_settings(), MemoryUsageStore())
    assert guard.daily_limit("matrix_traffic_elements") == 225  # 5 % von 4 500
    assert guard.daily_limit("autocomplete") == 450


def test_settings_defaults(monkeypatch) -> None:
    s = load_settings()
    assert s.free and s.live_traffic and s.max_stops == 12
    assert s.matrix_elements_per_month == 9000 and s.matrix_traffic_elements_per_month == 4500
    assert s.routes_traffic_per_month == 4500
    monkeypatch.setenv("MAX_STOPS", "30")
    assert load_settings().max_stops == 12  # im Kostenlos-Modus nie mehr als 12
    monkeypatch.setenv("COST_MODE", "full")
    assert load_settings().max_stops == 25


def test_addresses_fixture_has_six_stops() -> None:
    assert len(ADDRESSES) == 6


def test_api_time_windows_breaks_and_future_departure(client_factory) -> None:
    from datetime import datetime, timedelta

    from app.timeplan import LOCAL_TZ

    tomorrow = (datetime.now(LOCAL_TZ) + timedelta(days=1)).replace(
        hour=7, minute=0, second=0, microsecond=0
    )
    client, calls = client_factory()
    payload = _payload()
    payload["start_time"] = tomorrow.strftime("%Y-%m-%dT%H:%M")
    payload["time_profile_enabled"] = True
    # Kunde D (km 40) muss bis 07:50 bedient werden -> wird zuerst angefahren
    payload["stops"][3]["time_window_end"] = "07:50"
    response = client.post("/api/optimize", json=payload)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["optimized"]["order"][1] == 3
    plan = data["optimized"]["timeplan"]
    assert plan["window_violations"] == 0
    assert plan["stops"][1]["window_end"] == "07:50"
    assert data["original"]["timeplan"]["window_violations"] == 1
    assert data["time_dependent"] is True
    assert data["traffic_forecast"] is True
    matrix_body = next(c["body"] for c in calls if c["url"] == MATRIX_URL)
    assert matrix_body["departureTime"].endswith("Z")  # Verkehrsprognose zur Abfahrt


def test_api_rejects_past_start_and_bad_window(client_factory) -> None:
    client, calls = client_factory()
    payload = _payload()
    payload["start_time"] = "2020-01-01T08:00"
    response = client.post("/api/optimize", json=payload)
    assert response.status_code == 422 and "Vergangenheit" in response.json()["detail"]
    payload = _payload()
    payload["stops"][1]["time_window_start"] = "10:00"
    payload["stops"][1]["time_window_end"] = "09:00"
    assert client.post("/api/optimize", json=payload).status_code == 422
    assert calls == []
