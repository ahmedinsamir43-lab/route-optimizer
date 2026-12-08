"""Gerätestatus der Fahrer-App: Kopplungsbestätigung, Lebenszeichen, GPS."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.timeplan import LOCAL_TZ
from app.tms.devices import DeviceRegistry, client_kind
from app.tms.runtime import MemoryPersistence, Runtime, set_runtime

DAY = date(2026, 3, 18)


def test_registry_states() -> None:
    reg = DeviceRegistry()
    t0 = datetime(2026, 3, 18, 10, 0, tzinfo=LOCAL_TZ)
    assert reg.view("F-1", t0) is None
    reg.seen("F-1", "android", paired=True, now=t0)
    v = reg.view("F-1", t0 + timedelta(seconds=30))
    assert v is not None and v["state"] == "online" and v["client"] == "android"
    assert v["gps_seconds_ago"] is None and v["gps_active"] is False
    # Lebenszeichen ohne Kennung überschreibt die Geräteart nicht
    reg.seen("F-1", "unknown", position_source="driver_app", now=t0 + timedelta(minutes=1))
    v = reg.view("F-1", t0 + timedelta(minutes=2))
    assert v["client"] == "android" and v["gps_active"] is True and v["gps_source"] == "driver_app"
    assert reg.view("F-1", t0 + timedelta(minutes=10))["state"] == "idle"
    v = reg.view("F-1", t0 + timedelta(minutes=30))
    assert v["state"] == "offline" and v["gps_active"] is False
    # neue Kopplung ersetzt das Gerät
    reg.seen("F-1", "browser", paired=True, now=t0 + timedelta(hours=1))
    v = reg.view("F-1", t0 + timedelta(hours=1))
    assert v["client"] == "browser" and v["gps_seconds_ago"] is None
    assert client_kind("Android-App") == "android" and client_kind(None) == "unknown"


@pytest.fixture(scope="module")
def runtime() -> Runtime:
    rt = Runtime(day=DAY, persistence=MemoryPersistence())
    rt.demo.base()
    return rt


@pytest.fixture
def client(runtime: Runtime) -> Iterator[TestClient]:
    set_runtime(runtime)
    import main

    with TestClient(main.app) as c:
        yield c
    set_runtime(None)


def _demo(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/tms/auth/demo", json={"role": "dispatcher", "sid": secrets.token_urlsafe(18)}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _device(drivers: list[dict], did: str) -> dict | None:
    return next(d for d in drivers if d["id"] == did)["device"]


def test_pairing_confirmation_and_device_status(client: TestClient) -> None:
    hd = _demo(client)
    client.post("/api/tms/sim", headers=hd, json={"action": "pause"})
    overview = client.get("/api/tms/overview", headers=hd).json()
    running = next(t for t in overview["tours"] if t["status"] == "in_progress")
    did = running["driver"]["id"]
    assert _device(overview["drivers"], did) is None

    code = client.post("/api/tms/auth/pair", headers=hd, json={"driver_id": did}).json()["code"]
    r = client.get(f"/api/tms/auth/pair/{code}", headers=hd)
    assert r.status_code == 200 and r.json()["status"] == "pending"

    # andere Sandbox sieht den Code nicht
    assert client.get(f"/api/tms/auth/pair/{code}", headers=_demo(client)).json() == {
        "code": code,
        "status": "expired",
    }

    r = client.post(
        "/api/tms/auth/pair/redeem", json={"code": code}, headers={"X-TMS-Client": "android-app"}
    )
    assert r.status_code == 200, r.text
    hdr = {"Authorization": f"Bearer {r.json()['token']}", "X-TMS-Client": "android-app"}
    st = client.get(f"/api/tms/auth/pair/{code}", headers=hd).json()
    assert st["status"] == "redeemed" and st["client"] == "android" and st["driver_id"] == did

    dev = _device(client.get("/api/tms/drivers", headers=hd).json()["drivers"], did)
    assert dev["state"] == "online" and dev["client"] == "android" and dev["paired_at"]
    assert dev["gps_active"] is False and dev["paired_seconds_ago"] is not None

    assert client.get("/api/tms/driver/tours", headers=hdr).status_code == 200
    r = client.post(
        f"/api/tms/driver/tours/{running['id']}/positions",
        headers=hdr,
        json={"points": [{"lat": 50.1, "lng": 8.6}]},
    )
    assert r.status_code == 200, r.text
    dev = _device(client.get("/api/tms/overview", headers=hd).json()["drivers"], did)
    assert dev["gps_active"] is True and dev["gps_source"] == "driver_app"

    # Disposition in der Fahrer-App-Ansicht erzeugt kein Lebenszeichen für andere Fahrer
    other = next(d for d in overview["drivers"] if d["id"] != did)["id"]
    client.get(f"/api/tms/driver/tours?driver_id={other}", headers=hd)
    assert _device(client.get("/api/tms/drivers", headers=hd).json()["drivers"], other) is None
