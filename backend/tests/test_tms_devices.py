"""Gerätestatus der Fahrer-App: Kopplungsbestätigung, Lebenszeichen, GPS."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.timeplan import LOCAL_TZ
from app.tms.auth import verify_token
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


def _pair(client: TestClient, hd: dict[str, str], did: str, device: str | None) -> dict[str, str]:
    code = client.post("/api/tms/auth/pair", headers=hd, json={"driver_id": did}).json()["code"]
    headers = {"X-TMS-Client": "android-app"}
    if device:
        headers["X-TMS-Device"] = device
    r = client.post("/api/tms/auth/pair/redeem", json={"code": code}, headers=headers)
    assert r.status_code == 200, r.text
    out = {"Authorization": f"Bearer {r.json()['token']}", "X-TMS-Client": "android-app"}
    if device:
        out["X-TMS-Device"] = device
    return out


def _tours(client: TestClient, hdr: dict[str, str]):  # noqa: ANN202
    return client.get("/api/tms/driver/tours", headers=hdr)


def _binding(client: TestClient, hd: dict[str, str], did: str) -> dict | None:
    rows = client.get("/api/tms/drivers", headers=hd).json()["drivers"]
    return next(d for d in rows if d["id"] == did)["device_binding"]


def _redeem(client: TestClient, hd: dict[str, str], did: str, device: str):  # noqa: ANN202
    code = client.post("/api/tms/auth/pair", headers=hd, json={"driver_id": did}).json()["code"]
    r = client.post(
        "/api/tms/auth/pair/redeem",
        json={"code": code},
        headers={"X-TMS-Client": "android-app", "X-TMS-Device": device},
    )
    return code, r


def test_one_driver_per_device_and_unpair(client: TestClient, runtime: Runtime) -> None:
    hd = _demo(client)
    drivers = [d["id"] for d in client.get("/api/tms/drivers", headers=hd).json()["drivers"]]
    a, b = drivers[0], drivers[1]
    phone = "phone-" + secrets.token_hex(8)

    ha = _pair(client, hd, a, phone)
    assert _tours(client, ha).status_code == 200
    assert _binding(client, hd, a)["client"] == "android"

    # dasselbe Handy mit einem zweiten Fahrer: abgewiesen, Code bleibt gültig
    code, r = _redeem(client, hd, b, phone)
    assert r.status_code == 409 and "bereits mit" in r.json()["detail"]
    assert client.get(f"/api/tms/auth/pair/{code}", headers=hd).json()["status"] == "pending"
    assert _tours(client, ha).status_code == 200 and _binding(client, hd, b) is None

    # Fahrer A mit einem anderen Handy: abgewiesen
    _, r = _redeem(client, hd, a, "phone-" + secrets.token_hex(8))
    assert r.status_code == 409 and "anderen Gerät" in r.json()["detail"]

    # dasselbe Handy darf sich mit demselben Fahrer erneut koppeln
    ha2 = _pair(client, hd, a, phone)
    assert _tours(client, ha2).status_code == 200
    assert _tours(client, ha).status_code == 401  # ältere Sitzung desselben Geräts endet

    # Entkoppeln durch die Disposition
    r = client.post(f"/api/tms/drivers/{a}/device/unpair", headers=hd)
    assert r.status_code == 200, r.text
    r = _tours(client, ha2)
    assert r.status_code == 401 and "Disposition" in r.json()["detail"]
    assert r.headers["X-TMS-Reason"] == "device-unpaired"
    assert _binding(client, hd, a) is None
    assert _device(client.get("/api/tms/drivers", headers=hd).json()["drivers"], a) is None
    assert client.post(f"/api/tms/drivers/{a}/device/unpair", headers=hd).status_code == 409
    sandbox = runtime.demo._sandboxes[verify_token(hd["Authorization"][7:]).sid]
    assert [e.action for e in sandbox.dataset.audit][-1] == "device_unpair"

    # danach ist das Handy frei für Fahrer B
    hb = _pair(client, hd, b, phone)
    assert _tours(client, hb).status_code == 200

    # Abmelden in der App gibt das Gerät frei
    assert client.post("/api/tms/driver/device/release", headers=hb).json()["released"] is True
    assert _binding(client, hd, b) is None
    assert _tours(client, hb).status_code == 401
    ha3 = _pair(client, hd, a, phone)
    assert _tours(client, ha3).status_code == 200

    # Fahrersitzung darf nicht entkoppeln
    hc = _pair(client, hd, drivers[3], None)
    assert client.post(f"/api/tms/drivers/{a}/device/unpair", headers=hc).status_code == 403


def test_binding_adopted_by_fresh_sandbox(client: TestClient, runtime: Runtime) -> None:
    hd = _demo(client)
    did = client.get("/api/tms/drivers", headers=hd).json()["drivers"][2]["id"]
    phone = "phone-" + secrets.token_hex(8)
    hdr = _pair(client, hd, did, phone)
    # Sandbox verwerfen (wie nach Neustart der Instanz): Token gilt weiter, Kopplung wird übernommen
    sid = verify_token(hd["Authorization"][7:]).sid
    runtime.demo._sandboxes.pop(sid)
    assert _tours(client, hdr).status_code == 200
    ws = runtime.demo._sandboxes[sid]
    assert ws.dataset.drivers[did].device is not None
    assert ws.dataset.drivers[did].device.device_id == phone


def test_device_location_and_request(client: TestClient) -> None:
    """Standortfreigabe direkt nach der Kopplung, Standortanfrage der Disposition."""
    hd = _demo(client)
    client.post("/api/tms/sim", headers=hd, json={"action": "pause"})
    overview = client.get("/api/tms/overview", headers=hd).json()
    running = next(t for t in overview["tours"] if t["status"] == "in_progress")
    busy = {t["driver"]["id"] for t in overview["tours"] if t["driver"]}
    idle = next(d["id"] for d in overview["drivers"] if d["id"] not in busy)

    # Fahrer ohne laufende Tour: Gerätestandort nur im Gerätestatus
    hdr = _pair(client, hd, idle, "phone-" + secrets.token_hex(8))
    assert client.post(f"/api/tms/drivers/{idle}/location/request", headers=hdr).status_code == 403
    r = client.post(f"/api/tms/drivers/{idle}/location/request", headers=hd)
    assert r.status_code == 200, r.text
    status = client.get("/api/tms/driver/status", headers=hdr).json()
    assert status["location_request"] and status["unread"] == 0
    r = client.post(
        "/api/tms/driver/location", headers=hdr, json={"lat": 50.94, "lng": 6.96, "accuracy_m": 12}
    )
    assert r.status_code == 200 and r.json()["tour_id"] is None
    assert client.get("/api/tms/driver/status", headers=hdr).json()["location_request"] is None
    device = _device(client.get("/api/tms/overview", headers=hd).json()["drivers"], idle)
    assert device["position"]["lat"] == 50.94 and device["gps_active"] is True

    # Fahrer mit laufender Tour: Position wird zur Positionsmeldung der Tour
    did = running["driver"]["id"]
    hdr = _pair(client, hd, did, "phone-" + secrets.token_hex(8))
    r = client.post("/api/tms/driver/location", headers=hdr, json={"lat": 50.9, "lng": 7.0})
    assert r.status_code == 200 and r.json()["tour_id"] == running["id"]
    tour = client.get(f"/api/tms/tours/{running['id']}", headers=hd).json()["tour"]
    assert tour["position_source"] == "gps"

    # ohne gekoppeltes Gerät keine Anfrage; Disposition darf keinen Gerätestandort senden
    other = next(d["id"] for d in overview["drivers"] if d["id"] not in (idle, did))
    assert client.post(f"/api/tms/drivers/{other}/location/request", headers=hd).status_code == 409
    r = client.post("/api/tms/driver/location", headers=hd, json={"lat": 50.0, "lng": 7.0})
    assert r.status_code == 403
