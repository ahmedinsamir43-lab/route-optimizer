"""Tests der schreibenden TMS-Abläufe: Anmeldung, Rollen, Aufträge, Disposition,
Vorschläge, Fahrer-App, Ereignisse, Arbeitsbereichstrennung und Persistenz."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.timeplan import LOCAL_TZ
from app.tms.runtime import MemoryPersistence, Runtime, set_runtime

DAY = date(2026, 12, 4)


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


def demo(
    client: TestClient, role: str = "dispatcher", sid: str | None = None, **extra: str
) -> dict:
    sid = sid or secrets.token_urlsafe(18)
    r = client.post("/api/tms/auth/demo", json={"role": role, "sid": sid, **extra})
    assert r.status_code == 200, r.text
    body = r.json()
    return {"Authorization": f"Bearer {body['token']}", "_sid": body["principal"]["sid"]}


def h(headers: dict) -> dict:
    return {k: v for k, v in headers.items() if not k.startswith("_")}


def sim(client: TestClient, headers: dict, **body: object) -> None:
    r = client.post("/api/tms/sim", headers=h(headers), json=body)
    assert r.status_code == 200, r.text


ORDER = {
    "customer_id": "C-001",
    "delivery": {"name": "Werk Test", "address": "Teststraße 1", "city": "Bonn"},
    "delivery_date": DAY.isoformat(),
    "window_from": "14:00",
    "window_to": "17:00",
    "pallets": 2,
    "weight_kg": 600,
}


# --------------------------------------------------------------------------- Anmeldung


def test_roles_restrict_actions(client: TestClient) -> None:
    viewer = demo(client, "viewer")
    assert client.get("/api/tms/overview", headers=h(viewer)).status_code == 200
    assert client.post("/api/tms/orders", headers=h(viewer), json=ORDER).status_code == 403
    assert client.get("/api/tms/audit", headers=h(viewer)).status_code == 403
    controlling = demo(client, "controlling")
    assert client.get("/api/tms/finance", headers=h(controlling)).status_code == 200
    assert client.post("/api/tms/tours/x/release", headers=h(controlling)).status_code == 403
    driver = demo(client, "driver")
    assert client.get("/api/tms/overview", headers=h(driver)).status_code == 403
    assert client.get("/api/tms/driver/tours", headers=h(driver)).status_code == 200


def test_tampered_token_rejected(client: TestClient) -> None:
    headers = demo(client, "viewer")
    token = headers["Authorization"].split(" ")[1]
    body, sig = token.split(".")
    forged = {"Authorization": f"Bearer {body}x.{sig}"}
    assert client.get("/api/tms/overview", headers=forged).status_code == 401


def test_live_login_and_user_management(client: TestClient, runtime: Runtime, monkeypatch) -> None:  # noqa: ANN001
    ws = runtime.live.workspace()
    if not ws.dataset.users:
        monkeypatch.setenv("TMS_ADMIN_PASSWORD", "admin-passwort-123")
        monkeypatch.setenv("TMS_ADMIN_EMAIL", "admin@test.example")
        from app.tms.auth import bootstrap_admin

        bootstrap_admin(ws)
    bad = client.post(
        "/api/tms/auth/login", json={"email": "admin@test.example", "password": "falsch-falsch"}
    )
    assert bad.status_code == 401
    ok = client.post(
        "/api/tms/auth/login",
        json={"email": "admin@test.example", "password": "admin-passwort-123"},
    )
    assert ok.status_code == 200
    admin = {"Authorization": f"Bearer {ok.json()['token']}"}
    me = client.get("/api/tms/auth/me", headers=admin).json()
    assert me["principal"]["workspace"] == "live" and me["meta"]["simulated"] is False
    r = client.post(
        "/api/tms/users",
        headers=admin,
        json={
            "email": "dispo@test.example",
            "name": "Dispo",
            "role": "dispatcher",
            "password": "kurz",
        },
    )
    assert r.status_code == 422
    r = client.post(
        "/api/tms/users",
        headers=admin,
        json={
            "email": "dispo@test.example",
            "name": "Dispo",
            "role": "dispatcher",
            "password": "dispo-passwort-1",
        },
    )
    assert r.status_code == 201, r.text
    uid = r.json()["user"]["id"]
    login = client.post(
        "/api/tms/auth/login", json={"email": "dispo@test.example", "password": "dispo-passwort-1"}
    )
    dispo = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.get("/api/tms/users", headers=dispo).status_code == 403
    # Deaktivieren beendet die Sitzung
    client.patch(f"/api/tms/users/{uid}", headers=admin, json={"active": False})
    assert client.get("/api/tms/overview", headers=dispo).status_code == 401
    # letzter Administrator bleibt erhalten
    self_id = me["principal"]["user_id"]
    r = client.patch(f"/api/tms/users/{self_id}", headers=admin, json={"role": "viewer"})
    assert r.status_code == 409
    # Protokoll
    entries = client.get("/api/tms/audit", headers=admin).json()["entries"]
    assert any(e["entity"] == "user" and e["action"] == "create" for e in entries)


# --------------------------------------------------------------------------- Stammdaten


def test_masterdata_crud(client: TestClient) -> None:
    hd = h(demo(client, "admin"))
    r = client.post(
        "/api/tms/customers",
        headers=hd,
        json={
            "name": "Neu GmbH",
            "sites": [{"name": "Werk A", "city": "Köln"}],
            "depot_id": "D-KOE",
        },
    )
    assert r.status_code == 201, r.text
    cid = r.json()["customer"]["id"]
    assert r.json()["customer"]["sites"][0]["lat"] == pytest.approx(50.94, abs=0.1)
    r = client.post(
        "/api/tms/customers",
        headers=hd,
        json={"name": "Ohne Ort", "sites": [{"name": "X", "city": "Nirgendwo"}]},
    )
    assert r.status_code == 422
    r = client.put(
        f"/api/tms/customers/{cid}",
        headers=hd,
        json={"name": "Neu GmbH & Co. KG", "sites": [{"name": "Werk A", "city": "Bonn"}]},
    )
    assert r.json()["customer"]["name"] == "Neu GmbH & Co. KG"
    assert client.delete(f"/api/tms/customers/{cid}", headers=hd).status_code == 200
    assert client.delete("/api/tms/customers/C-001", headers=hd).status_code == 409

    r = client.post(
        "/api/tms/drivers",
        headers=hd,
        json={"name": "Neu Fahrer", "license_classes": ["B"], "depot_id": "D-KOE"},
    )
    did = r.json()["driver"]["id"]
    r = client.post(
        "/api/tms/vehicles",
        headers=hd,
        json={"plate": "k-xy 1", "type_code": "LKW12", "depot_id": "D-KOE", "driver_id": did},
    )
    assert r.status_code == 422  # Klasse C fehlt
    r = client.post(
        "/api/tms/vehicles",
        headers=hd,
        json={"plate": "k-xy 1", "type_code": "VAN35", "depot_id": "D-KOE", "driver_id": did},
    )
    assert r.status_code == 201
    vid = r.json()["vehicle"]["id"]
    assert r.json()["vehicle"]["plate"] == "K-XY 1"
    drivers = {d["id"]: d for d in client.get("/api/tms/drivers", headers=hd).json()["drivers"]}
    assert drivers[did]["vehicle_id"] == vid
    r = client.post(
        f"/api/tms/vehicles/{vid}/maintenance",
        headers=hd,
        json={"day": DAY.isoformat(), "kind": "Inspektion", "odometer_km": 1200, "cost_eur": 320},
    )
    assert r.json()["vehicle"]["maintenance_log"][0]["kind"] == "Inspektion"
    r = client.post(
        f"/api/tms/drivers/{did}/absences",
        headers=hd,
        json={"start": DAY.isoformat(), "end": DAY.isoformat(), "reason": "Arzttermin"},
    )
    assert r.status_code == 200
    assert client.delete(f"/api/tms/drivers/{did}/absences/0", headers=hd).status_code == 200


# --------------------------------------------------------------------------- Aufträge


def test_order_lifecycle_and_validation(client: TestClient) -> None:
    hd = h(demo(client, "dispatcher"))
    bad = {**ORDER, "window_from": "17:00", "window_to": "14:00"}
    assert client.post("/api/tms/orders", headers=hd, json=bad).status_code == 422
    r = client.post("/api/tms/orders", headers=hd, json=ORDER)
    assert r.status_code == 201
    order = r.json()["order"]
    assert order["status"] == "open" and order["price_eur"] > 0 and order["depot_id"] == "D-KOE"
    r = client.put(f"/api/tms/orders/{order['id']}", headers=hd, json={**ORDER, "pallets": 3})
    assert r.json()["order"]["pallets"] == 3
    r = client.post(
        f"/api/tms/orders/{order['id']}/status", headers=hd, json={"status": "cancelled"}
    )
    assert r.json()["order"]["status"] == "cancelled"
    r = client.post(f"/api/tms/orders/{order['id']}/status", headers=hd, json={"status": "open"})
    assert r.status_code == 409


def test_csv_import(client: TestClient) -> None:
    hd = h(demo(client, "dispatcher"))
    csv_text = (
        "kunde;empfaenger;lieferadresse;ort;datum;von;bis;paletten;gewicht_kg;prioritaet\n"
        "C-001;Werk 1;Hauptstr. 1;Bonn;04.12.2026;14:00;17:00;2;500;hoch\n"
        "C-002;Werk 2;;Düsseldorf;2026-12-05;08:00;12:00;4;;normal\n"
    )
    r = client.post("/api/tms/orders/import", headers=hd, json={"content": csv_text})
    assert r.json()["valid"] == 2 and not r.json()["errors"] and not r.json()["created"]
    r = client.post(
        "/api/tms/orders/import", headers=hd, json={"content": csv_text, "dry_run": False}
    )
    assert len(r.json()["created"]) == 2
    broken = csv_text + "Unbekannt;X;;Bonn;04.12.2026;14:00;17:00;1;;\n"
    r = client.post(
        "/api/tms/orders/import", headers=hd, json={"content": broken, "dry_run": False}
    )
    assert r.json()["errors"][0]["line"] == 4 and not r.json()["created"]


# --------------------------------------------------------------------------- Disposition


def _free_orders(client: TestClient, hd: dict, depot: str, day: date) -> list[str]:
    d = client.get(f"/api/tms/dispatch?date={day.isoformat()}", headers=hd).json()
    return [
        o["id"]
        for o in d["orders"]
        if o["planning_status"] == "open"
        and o["depot_id"] == depot
        and o["delivery_window_start"].startswith(day.isoformat())
    ]


def test_tour_lifecycle(client: TestClient) -> None:
    hd = h(demo(client, "dispatcher"))
    tomorrow = DAY + timedelta(days=1)
    orders = _free_orders(client, hd, "D-KOE", tomorrow)
    assert orders
    body = {
        "depot_id": "D-KOE",
        "vehicle_id": "V-005",  # Sattelzug: ausreichend Nutzlast für alle freien Aufträge
        "driver_id": "F-005",
        "start": datetime.combine(tomorrow, datetime.min.time(), LOCAL_TZ)
        .replace(hour=6)
        .isoformat(),
        "order_ids": orders,
    }
    preview = client.post("/api/tms/tours/preview", headers=hd, json=body).json()
    assert preview["ok"] and preview["plan"]["stops"][0]["kind"] == "depot_start"
    r = client.post("/api/tms/tours", headers=hd, json=body)
    assert r.status_code == 201, r.text
    tour = r.json()["tour"]
    assert tour["status"] == "draft"
    # Doppelbelegung desselben Fahrzeugs
    other = {**body, "driver_id": "F-002", "order_ids": orders[:1]}
    assert client.post("/api/tms/tours", headers=hd, json=other).status_code == 409
    r = client.post(f"/api/tms/tours/{tour['id']}/release", headers=hd)
    assert r.json()["tour"]["status"] == "assigned"
    listed = {o["id"]: o for o in client.get("/api/tms/orders", headers=hd).json()["orders"]}
    assert all(listed[o]["planning_status"] == "assigned" for o in orders)
    # Startzeit verschieben -> neu geplant
    later = body["start"].replace("T06:", "T08:")
    r = client.patch(f"/api/tms/tours/{tour['id']}", headers=hd, json={"start": later})
    assert r.status_code == 200 and r.json()["tour"]["version"] == 2
    r = client.post(f"/api/tms/tours/{tour['id']}/cancel", headers=hd, json={"reason": "Test"})
    assert r.json()["tour"]["status"] == "cancelled"
    listed = {o["id"]: o for o in client.get("/api/tms/orders", headers=hd).json()["orders"]}
    assert all(listed[o]["planning_status"] == "open" for o in orders)


def test_absent_driver_rejected(client: TestClient) -> None:
    hd = h(demo(client, "dispatcher"))
    drivers = client.get("/api/tms/drivers", headers=hd).json()["drivers"]
    tomorrow = DAY + timedelta(days=1)
    absent = next(
        d
        for d in drivers
        if any(a["start"] <= tomorrow.isoformat() <= a["end"] for a in d["absences"])
    )
    orders = _free_orders(client, hd, absent["depot_id"], tomorrow)
    vehicles = client.get("/api/tms/vehicles", headers=hd).json()["vehicles"]
    vehicle = next(
        v
        for v in vehicles
        if v["depot_id"] == absent["depot_id"] and v["availability"] == "available"
    )
    body = {
        "depot_id": absent["depot_id"],
        "vehicle_id": vehicle["id"],
        "driver_id": absent["id"],
        "start": f"{tomorrow.isoformat()}T07:00:00+01:00",
        "order_ids": orders[:1],
    }
    r = client.post("/api/tms/tours", headers=hd, json=body)
    assert r.status_code == 422 and "abwesend" in r.json()["detail"]


def test_auto_plan_creates_drafts(client: TestClient) -> None:
    hd = h(demo(client, "dispatcher"))
    tomorrow = (DAY + timedelta(days=1)).isoformat()
    r = client.post(
        "/api/tms/dispatch/auto-plan", headers=hd, json={"day": tomorrow, "depot_id": "D-FRA"}
    )
    assert r.status_code == 200, r.text
    proposal = r.json()["proposal"]
    assert proposal["status"] == "pending" and proposal["tours"]
    r = client.post(f"/api/tms/proposals/{proposal['id']}/accept", headers=hd)
    assert r.status_code == 200
    created = r.json()["proposal"]["summary"]["created"]
    tours = client.get(f"/api/tms/tours?date={tomorrow}", headers=hd).json()["tours"]
    assert {t["id"] for t in tours} >= set(created)
    assert all(t["status"] == "draft" for t in tours if t["id"] in created)
    # erneute Bestätigung nicht möglich
    assert client.post(f"/api/tms/proposals/{proposal['id']}/accept", headers=hd).status_code == 409


# --------------------------------------------------------------------------- Ausführung


def test_reoptimize_requires_confirmation_and_detects_stale(client: TestClient) -> None:
    hd = demo(client, "dispatcher")
    sim(client, hd, action="pause")
    tours = client.get("/api/tms/overview", headers=h(hd)).json()["tours"]
    running = next(
        t for t in tours if t["status"] == "in_progress" and "breakdown" not in t["events"]
    )
    before = client.get(f"/api/tms/tours/{running['id']}", headers=h(hd)).json()["tour"]
    r = client.post(f"/api/tms/tours/{running['id']}/reoptimize", headers=h(hd))
    assert r.status_code == 200, r.text
    proposal = r.json()["proposal"]
    unchanged = client.get(f"/api/tms/tours/{running['id']}", headers=h(hd)).json()["tour"]
    assert unchanged["version"] == before["version"]  # noch nicht wirksam
    # Änderung an der Tour -> Vorschlag veraltet
    client.post(
        f"/api/tms/sim/tours/{running['id']}/scenario",
        headers=h(hd),
        json={"kind": "traffic", "minutes": 30},
    )
    r = client.post(f"/api/tms/proposals/{proposal['id']}/accept", headers=h(hd))
    assert r.status_code == 409
    r = client.post(f"/api/tms/tours/{running['id']}/reoptimize", headers=h(hd))
    proposal = r.json()["proposal"]
    r = client.post(f"/api/tms/proposals/{proposal['id']}/accept", headers=h(hd))
    assert r.status_code == 200
    after = client.get(f"/api/tms/tours/{running['id']}", headers=h(hd)).json()["tour"]
    assert after["version"] == before["version"] + 1
    done_before = [s for s in before["stops"] if s["state"] == "done"]
    done_after = [s for s in after["stops"] if s["state"] == "done"]
    assert [s["order_id"] for s in done_before] == [s["order_id"] for s in done_after][
        : len(done_before)
    ]


def test_breakdown_does_not_abort_tour(client: TestClient) -> None:
    """Panne: Stillstand mit kritischem Ereignis, danach läuft die Tour verspätet weiter."""
    hd = demo(client, "dispatcher")
    sim(client, hd, action="pause")
    overview = client.get("/api/tms/overview", headers=h(hd)).json()
    now = overview["meta"]["now"]
    running = next(t for t in overview["tours"] if t["status"] == "in_progress" and not t["events"])
    r = client.post(
        f"/api/tms/sim/tours/{running['id']}/scenario",
        headers=h(hd),
        json={"kind": "breakdown", "minutes": 45},
    )
    assert r.status_code == 200, r.text
    # Ereignis tritt zeitnah ein (Vorlauf rund 15 s), nicht erst nach Minuten
    sim(client, hd, action="time", time=_later(now, 2))
    tours = {t["id"]: t for t in client.get("/api/tms/overview", headers=h(hd)).json()["tours"]}
    broken = tours[running["id"]]
    assert broken["status"] == "in_progress" and broken["state"] == "critical"
    assert "breakdown" in broken["events"] and broken["resume_at"]
    incidents = client.get("/api/tms/incidents", headers=h(hd)).json()["incidents"]
    assert any(i["kind"] == "breakdown" and i["tour_id"] == running["id"] for i in incidents)
    # Ersatzfahrzeug entfällt: die Tour wird nicht abgebrochen
    r = client.post(f"/api/tms/tours/{running['id']}/replacement", headers=h(hd), json={})
    assert r.status_code == 409
    sim(client, hd, action="time", time=_later(now, 70))
    after = next(
        t
        for t in client.get("/api/tms/overview", headers=h(hd)).json()["tours"]
        if t["id"] == running["id"]
    )
    assert after["status"] in ("in_progress", "completed") and "breakdown" not in after["events"]
    assert after["delay_minutes"] >= 40


def _later(now: str, minutes: int) -> str:
    return f"{datetime.fromisoformat(now) + timedelta(minutes=minutes):%H:%M}"


def test_driver_app_flow(client: TestClient) -> None:
    dispatcher = demo(client, "dispatcher")
    sid = dispatcher["_sid"]
    sim(client, dispatcher, action="pause")
    overview = client.get("/api/tms/overview", headers=h(dispatcher)).json()
    planned = next(t for t in overview["tours"] if t["status"] == "assigned")
    driver = demo(client, "driver", sid=sid, driver_id=planned["driver"]["id"])
    other = demo(
        client,
        "driver",
        sid=sid,
        driver_id="F-001" if planned["driver"]["id"] != "F-001" else "F-002",
    )
    tid = planned["id"]
    assert client.post(f"/api/tms/driver/tours/{tid}/start", headers=h(other)).status_code == 403
    r = client.post(f"/api/tms/driver/tours/{tid}/start", headers=h(driver))
    assert r.status_code == 200 and r.json()["tour"]["mode"] == "reported"
    stops = r.json()["tour"]["stops"]
    r = client.post(
        f"/api/tms/driver/tours/{tid}/stops/depot_start/complete", headers=h(driver), json={}
    )
    assert r.status_code == 200
    first, second = stops[1]["id"], stops[2]["id"]
    # Reihenfolge: zweiten Stopp nicht vor Abschluss des ersten anfahren
    assert (
        client.post(
            f"/api/tms/driver/tours/{tid}/stops/{first}/arrive", headers=h(driver)
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/tms/driver/tours/{tid}/stops/{second}/arrive", headers=h(driver)
        ).status_code
        == 409
    )
    r = client.post(
        f"/api/tms/driver/tours/{tid}/stops/{first}/complete",
        headers=h(driver),
        json={"pod_name": "M. Muster"},
    )
    assert r.status_code == 200
    r = client.post(
        f"/api/tms/driver/tours/{tid}/stops/{second}/fail",
        headers=h(driver),
        json={"reason": "Annahme verweigert"},
    )
    assert r.status_code == 200
    r = client.post(
        f"/api/tms/driver/tours/{tid}/position", headers=h(driver), json={"lat": 50.9, "lng": 7.0}
    )
    assert r.json()["stored"] is True
    orders = {
        o["id"]: o for o in client.get("/api/tms/orders", headers=h(dispatcher)).json()["orders"]
    }
    assert orders[first]["status"] == "delivered"
    assert orders[second]["planning_status"] == "open" and orders[second]["tour_id"] is None
    tour = client.get(f"/api/tms/tours/{tid}", headers=h(dispatcher)).json()["tour"]
    assert tour["execution_mode"] == "reported" and tour["position_source"] == "gps"
    # Prognose ab GPS-Position: Restroute, Mehrkosten, Tagesgrenzen, Kundenkontakt
    fc = tour["forecast"]
    assert fc["source"] == "gps" and fc["path"][0] == {"lat": 50.9, "lng": 7.0}
    assert {c["key"] for c in fc["checks"]} == {"drive", "work", "shift"}
    assert set(fc["extra_cost"]) >= {"fuel_eur", "labor_eur", "total_eur"}
    stop = next(s for s in tour["stops"] if s["kind"] == "delivery" and s["state"] == "open")
    assert stop["contact"] is not None and "phone" in stop["contact"]
    drivers = client.get("/api/tms/drivers", headers=h(dispatcher)).json()["drivers"]
    row = next(d for d in drivers if d["tour_id"] == tid)
    assert row["end_delay_minutes"] == fc["end_delay_minutes"]
    assert row["duty_forecast"]["state"] == fc["state"]
    draft = client.get(f"/api/tms/orders/{stop['order_id']}/notification", headers=h(dispatcher))
    assert draft.status_code == 200 and draft.json()["planned_arrival"]
    # Pannenmeldung erzeugt ein kritisches Ereignis; die Tour läuft weiter (kein Abbruch)
    r = client.post(
        f"/api/tms/driver/tours/{tid}/incident",
        headers=h(driver),
        json={"kind": "breakdown", "message": "Motorschaden"},
    )
    assert r.status_code == 201
    tour = client.get(f"/api/tms/tours/{tid}", headers=h(dispatcher)).json()["tour"]
    assert tour["status"] == "in_progress"
    incidents = client.get("/api/tms/incidents", headers=h(dispatcher)).json()["incidents"]
    report = next(i for i in incidents if i["source"] == "driver_report")
    r = client.post(
        f"/api/tms/incidents/{report['id']}", headers=h(dispatcher), json={"action": "resolve"}
    )
    assert r.json()["incident"]["status"] == "resolved"


def test_sandboxes_are_isolated(client: TestClient) -> None:
    a, b = demo(client, "dispatcher"), demo(client, "dispatcher")
    r = client.post("/api/tms/orders", headers=h(a), json=ORDER)
    oid = r.json()["order"]["id"]
    ids_b = {o["id"] for o in client.get("/api/tms/orders", headers=h(b)).json()["orders"]}
    assert oid not in ids_b
    count_a = len(client.get("/api/tms/orders", headers=h(a)).json()["orders"])
    count_b = len(client.get("/api/tms/orders", headers=h(b)).json()["orders"])
    assert count_a == count_b + 1


def test_live_persistence_roundtrip(runtime: Runtime) -> None:
    from app.tms import commands as cmd
    from app.tms.runtime import Actor
    from app.tms.schemas import DepotIn

    persistence = MemoryPersistence()
    rt = Runtime(day=DAY, persistence=persistence)
    ws = rt.live.workspace()
    with ws.change(Actor("Test", "admin"), "create", "depot") as s:
        cmd.save_depot(
            s,
            DepotIn.model_validate(
                {
                    "code": "HAM",
                    "name": "Depot Hamburg",
                    "location": {"name": "Depot", "city": "Hamburg", "lat": 53.55, "lng": 10.0},
                }
            ),
        )
    reloaded = Runtime(day=DAY, persistence=persistence).live.workspace()
    assert "D-HAM" in reloaded.dataset.depots
    assert reloaded.dataset.audit and reloaded.dataset.audit[-1].entity == "depot"
    assert reloaded.dataset.source == "live" and not reloaded.dataset.simulated


# --------------------------------------------------------------------------- Gerätekopplung


def test_pairing_demo_joins_same_sandbox(client: TestClient) -> None:
    from app.tms import api as tms_api

    tms_api.login_limiter.reset()
    dispatcher = demo(client, "dispatcher")
    viewer = demo(client, "viewer", sid=dispatcher["_sid"])
    assert (
        client.post(
            "/api/tms/auth/pair", headers=h(viewer), json={"driver_id": "F-001"}
        ).status_code
        == 403
    )
    r = client.post("/api/tms/auth/pair", headers=h(dispatcher), json={"driver_id": "F-001"})
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    assert len(code) == 6 and r.json()["path"] == f"/fahrer-app?code={code}"
    r = client.post("/api/tms/auth/pair/redeem", json={"code": code})
    assert r.status_code == 200, r.text
    principal = r.json()["principal"]
    assert principal["role"] == "driver" and principal["driver_id"] == "F-001"
    assert principal["sid"] == dispatcher["_sid"]  # dieselbe Sandbox wie die Disposition
    driver = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/tms/driver/tours", headers=driver).status_code == 200
    # Einmalig gültig
    assert client.post("/api/tms/auth/pair/redeem", json={"code": code}).status_code == 401
    assert (
        client.post(
            "/api/tms/auth/pair", headers=h(dispatcher), json={"driver_id": "F-999"}
        ).status_code
        == 404
    )
    assert client.post("/api/tms/auth/pair/redeem", json={"code": "12ab56"}).status_code == 422


def test_pairing_live_creates_device_account(
    client: TestClient, runtime: Runtime, monkeypatch
) -> None:  # noqa: ANN001
    from app.tms import api as tms_api
    from app.tms.auth import Principal, issue_token
    from app.tms.domain import Role

    tms_api.login_limiter.reset()
    ws = runtime.live.workspace()
    base = runtime.demo.base()
    template = next(iter(base.drivers.values()))
    with ws.lock:
        ws.dataset.drivers["F-LIVE"] = template.model_copy(update={"id": "F-LIVE", "active": True})
    dispo = Principal(workspace="live", role=Role.DISPATCHER, name="Dispo", user_id="U-TMP")
    from datetime import datetime

    from app.tms.domain import User

    monkeypatch.setitem(
        ws.dataset.users,
        "U-TMP",
        User(
            id="U-TMP",
            email="tmp@test.example",
            name="Dispo",
            role=Role.DISPATCHER,
            password_hash="x",
            created_at=datetime(2026, 1, 1),
        ),
    )
    hd = {"Authorization": f"Bearer {issue_token(dispo)}"}
    r = client.post("/api/tms/auth/pair", headers=hd, json={"driver_id": "F-LIVE"})
    assert r.status_code == 201, r.text
    accounts = [u for u in ws.dataset.users.values() if u.driver_id == "F-LIVE"]
    assert len(accounts) == 1 and accounts[0].role == Role.DRIVER
    r = client.post("/api/tms/auth/pair/redeem", json={"code": r.json()["code"]})
    assert r.status_code == 200, r.text
    principal = r.json()["principal"]
    assert principal["workspace"] == "live" and principal["driver_id"] == "F-LIVE"
    driver = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get("/api/tms/driver/tours", headers=driver).status_code == 200
    # zweite Kopplung nutzt dasselbe Konto
    client.post("/api/tms/auth/pair", headers=hd, json={"driver_id": "F-LIVE"})
    assert len([u for u in ws.dataset.users.values() if u.driver_id == "F-LIVE"]) == 1


def test_driver_takes_over_running_simulated_tour(client: TestClient) -> None:
    dispatcher = demo(client, "dispatcher")
    sim(client, dispatcher, action="pause")
    overview = client.get("/api/tms/overview", headers=h(dispatcher)).json()
    running = next(t for t in overview["tours"] if t["status"] == "in_progress")
    driver = demo(client, "driver", sid=dispatcher["_sid"], driver_id=running["driver"]["id"])
    tours = client.get("/api/tms/driver/tours", headers=h(driver)).json()["tours"]
    view = next(t for t in tours if t["id"] == running["id"])
    # Anzeige folgt der Simulation: gestartet, erster Stopp bereits erledigt
    assert view["status"] == "in_progress" and view["started_at"] is not None
    assert view["stops"][0]["exec_status"] == "done"
    nxt = next(s for s in view["stops"] if s["exec_status"] in ("open", "arrived"))
    action = "complete" if nxt["exec_status"] == "arrived" else "arrive"
    r = client.post(
        f"/api/tms/driver/tours/{running['id']}/stops/{nxt['id']}/{action}",
        headers=h(driver),
        json={},
    )
    assert r.status_code == 200, r.text
    assert r.json()["tour"]["mode"] == "reported" and r.json()["tour"]["status"] == "in_progress"
    # Abgeschlossene simulierte Touren erscheinen als abgeschlossen
    done = [t for t in overview["tours"] if t["status"] == "completed"]
    if done:
        other = demo(client, "driver", sid=dispatcher["_sid"], driver_id=done[0]["driver"]["id"])
        views = client.get("/api/tms/driver/tours", headers=h(other)).json()["tours"]
        assert next(t for t in views if t["id"] == done[0]["id"])["status"] == "completed"
