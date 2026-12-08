"""Nachrichten Disposition ↔ Fahrer und Routenabweichung aus GPS-Meldungen."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.tms.config import TmsConfig
from app.tms.execution import route_offset
from app.tms.runtime import MemoryPersistence, Runtime, set_runtime

DAY = date(2026, 3, 18)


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
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _pair(client: TestClient, hd: dict[str, str], did: str) -> dict[str, str]:
    code = client.post("/api/tms/auth/pair", headers=hd, json={"driver_id": did}).json()["code"]
    device = "phone-" + secrets.token_hex(8)
    r = client.post(
        "/api/tms/auth/pair/redeem", json={"code": code}, headers={"X-TMS-Device": device}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}", "X-TMS-Device": device}


def test_route_offset_levels() -> None:
    cfg = TmsConfig()
    path = [(50.94, 6.96), (50.11, 8.68)]  # Köln – Frankfurt (≈ 152 km)
    assert route_offset((50.5, 7.8), path, cfg)[1] is None  # nahe der Luftlinie
    # Toleranz wächst mit der Abschnittslänge: 20 % bzw. 40 % von ≈ 152 km
    assert route_offset((50.75, 7.95), path, cfg)[1] is None  # ≈ 27 km seitlich
    d, level = route_offset((50.95, 8.2), path, cfg)  # ≈ 57 km seitlich
    assert level == "warning" and 50 < d < 65
    assert route_offset((51.0, 8.4), path, cfg)[1] == "critical"  # ≈ 71 km
    d, level = route_offset((52.52, 13.40), path, cfg)  # Berlin
    assert level == "critical" and d > 300
    assert route_offset((50.0, 8.0), [(50.0, 8.0)], cfg) == (0.0, None)


def test_messages_between_dispatch_and_driver(client: TestClient) -> None:
    hd = _demo(client)
    client.post("/api/tms/sim", headers=hd, json={"action": "pause"})
    overview = client.get("/api/tms/overview", headers=hd).json()
    running = next(t for t in overview["tours"] if t["status"] == "in_progress")
    did = running["driver"]["id"]
    hdr = _pair(client, hd, did)

    r = client.post(
        "/api/tms/messages", headers=hd, json={"driver_id": did, "text": "Bitte melden"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["message"]["tour_id"] == running["id"]
    assert (
        client.post(
            "/api/tms/messages", headers=hd, json={"driver_id": did, "text": " "}
        ).status_code
        == 422
    )

    inbox = client.get("/api/tms/driver/messages", headers=hdr).json()
    assert inbox["unread"] == 1 and inbox["messages"][0]["text"] == "Bitte melden"
    assert client.post("/api/tms/driver/messages/read", headers=hdr).json()["read"] == 1
    assert client.get("/api/tms/driver/messages", headers=hdr).json()["unread"] == 0

    r = client.post("/api/tms/driver/messages", headers=hdr, json={"text": "Stau auf der A3"})
    assert r.status_code == 201 and r.json()["message"]["sender"] == "driver"
    summary = client.get("/api/tms/messages", headers=hd).json()["threads"]
    row = next(t for t in summary if t["driver_id"] == did)
    assert row["unread"] == 1 and row["last"]["text"] == "Stau auf der A3"
    drivers = client.get("/api/tms/drivers", headers=hd).json()["drivers"]
    assert next(d for d in drivers if d["id"] == did)["unread_messages"] == 1

    thread = client.get(f"/api/tms/messages/{did}", headers=hd).json()["messages"]
    assert [m["sender"] for m in thread] == ["dispatch", "driver"]
    assert thread[0]["read_at"] is not None
    assert client.post("/api/tms/messages/read", headers=hd, json={"driver_id": did}).json() == {
        "read": 1
    }
    # Fahrer sieht nur eigene Nachrichten, darf keine Übersicht lesen
    assert client.get("/api/tms/messages", headers=hdr).status_code == 403
    # andere Sandbox sieht nichts
    assert client.get("/api/tms/messages", headers=_demo(client)).json()["threads"] == []


def test_far_off_route_is_critical(client: TestClient) -> None:
    hd = _demo(client)
    client.post("/api/tms/sim", headers=hd, json={"action": "pause"})
    overview = client.get("/api/tms/overview", headers=hd).json()
    running = next(
        t
        for t in overview["tours"]
        if t["status"] == "in_progress" and "route_deviation" not in t["events"]
    )
    hdr = _pair(client, hd, running["driver"]["id"])
    path = f"/api/tms/driver/tours/{running['id']}/positions"
    near = running["position"]
    r = client.post(path, headers=hdr, json={"points": [{"lat": near["lat"], "lng": near["lng"]}]})
    assert r.status_code == 200, r.text
    tour = client.get(f"/api/tms/tours/{running['id']}", headers=hd).json()["tour"]
    assert "route_deviation" not in tour["events"] and tour["position_source"] == "gps"

    r = client.post(path, headers=hdr, json={"points": [{"lat": 52.52, "lng": 13.40}]})
    assert r.status_code == 200, r.text
    tour = client.get(f"/api/tms/tours/{running['id']}", headers=hd).json()["tour"]
    assert tour["state"] == "critical" and "off_route" in tour["events"]
    assert tour["off_route_km"] > 200
    incidents = client.get("/api/tms/incidents", headers=hd).json()["incidents"]
    inc = next(
        i for i in incidents if i["kind"] == "route_deviation" and i["tour_id"] == running["id"]
    )
    assert inc["severity"] == "critical"
