"""Tätigkeitsprotokoll, Lenk-/Ruhezeitauswertung und Offline-Rückmeldungen der Fahrer-App."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.timeplan import LOCAL_TZ
from app.tms import duty
from app.tms.domain import DutyEntry
from app.tms.runtime import MemoryPersistence, RealClock, Runtime, Snapshot, set_runtime

DAY = date(2026, 12, 4)  # Freitag
T0 = datetime(2026, 12, 4, 6, 0, tzinfo=LOCAL_TZ)


def log(*steps: tuple[float, str], start: datetime = T0) -> tuple[list[DutyEntry], datetime]:
    """Protokoll aus (Minuten, Tätigkeit)-Schritten; Rückgabe: Einträge und Endzeitpunkt."""
    t = start
    entries = []
    for minutes, activity in steps:
        entries.append(DutyEntry(at=t, activity=activity))
        t += timedelta(minutes=minutes)
    return entries, t


def check(result: dict, key: str) -> dict:
    return next(c for c in result["checks"] if c["key"] == key)


# --------------------------------------------------------------------------- Regeln


def test_block_driving_limit_and_break() -> None:
    entries, now = log((270, "driving"))
    r = duty.evaluate(entries, now)
    c = check(r, "drive_block")
    assert c["value_minutes"] == 270 and c["remaining_minutes"] == 0 and c["state"] == "warn"
    assert c["due_at"] == now.isoformat()
    entries, now = log((285, "driving"))
    assert check(duty.evaluate(entries, now), "drive_block")["state"] == "violation"
    entries, now = log((200, "driving"), (45, "break"), (60, "driving"))
    assert check(duty.evaluate(entries, now), "drive_block")["value_minutes"] == 60


def test_split_break_15_plus_30() -> None:
    entries, now = log((120, "driving"), (15, "break"), (100, "driving"))
    r = duty.evaluate(entries, now)
    c = check(r, "drive_block")
    assert c["value_minutes"] == 220 and c["break_minutes"] == 30
    entries, now = log(
        (120, "driving"), (15, "break"), (100, "driving"), (30, "break"), (10, "driving")
    )
    assert check(duty.evaluate(entries, now), "drive_block")["value_minutes"] == 10
    # Bereitschaft und andere Arbeit unterbrechen die Lenkzeit nicht
    entries, now = log((150, "driving"), (60, "available"), (30, "work"), (130, "driving"))
    assert check(duty.evaluate(entries, now), "drive_block")["state"] == "violation"


def test_daily_rest_starts_new_shift_and_counts_reduced_rests() -> None:
    entries, now = log(
        (600, "driving"),
        (600, "rest"),  # 10 h: reduzierte tägliche Ruhezeit
        (120, "driving"),
    )
    r = duty.evaluate(entries, now)
    assert check(r, "drive_day")["value_minutes"] == 120
    assert r["daily_rest"]["reduced_used"] == 1 and r["daily_rest"]["last_minutes"] == 600
    shift_start = datetime.fromisoformat(r["shift_start"])
    assert shift_start == T0 + timedelta(minutes=1200)
    latest = datetime.fromisoformat(r["daily_rest"]["latest_start_reduced"])
    assert latest == shift_start + timedelta(hours=15)


def test_extended_days_limit_daily_driving() -> None:
    monday = datetime(2026, 11, 30, 6, 0, tzinfo=LOCAL_TZ)
    steps: list[tuple[float, str]] = []
    for _ in range(2):  # Mo, Di: je 10 h Lenkzeit (mit Pausen)
        steps += [(270, "driving"), (45, "break"), (270, "driving"), (45, "break"), (60, "driving")]
        steps += [(1440 - 690, "rest")]
    steps += [(60, "driving")]
    entries, now = log(*steps, start=monday)
    r = duty.evaluate(entries, now)
    day = check(r, "drive_day")
    assert day["limit_minutes"] == 540 and "ausgeschöpft" in day["hint"]
    assert check(r, "drive_week")["value_minutes"] == 2 * 600 + 60


def test_working_time_without_break_is_flagged() -> None:
    entries, now = log((200, "work"), (10, "break"), (170, "driving"))
    r = duty.evaluate(entries, now)
    assert check(r, "work_block")["state"] == "violation"  # 6 h 10 min ohne 15-min-Pause
    assert r["violations"]


def test_stale_activity_is_not_counted_forever() -> None:
    entries, now = log((60 * 30, "driving"))  # 30 h „Lenken“ ohne Abschluss
    r = duty.evaluate(entries, now)
    assert r["timeline"][-1]["activity"] == "unknown"
    assert check(r, "drive_day")["value_minutes"] <= duty.STALE_MINUTES


def test_ongoing_daily_rest() -> None:
    entries, now = log((300, "driving"), (600, "rest"))
    r = duty.evaluate(entries, now)
    assert r["in_daily_rest"] is True
    assert check(r, "drive_block")["value_minutes"] == 0
    assert check(r, "drive_day")["value_minutes"] == 300  # abgeschlossene Schicht bleibt sichtbar


def test_record_skips_duplicates_and_prunes() -> None:
    from app.tms.domain import Driver, DriverStatus

    d = Driver(
        id="F-X",
        name="X",
        phone="",
        email="x@example.org",
        license_classes=["CE"],
        depot_id="D-1",
        shift_start="06:00",
        shift_end="16:00",
        status=DriverStatus.AVAILABLE,
    )
    assert duty.record(d, T0, "driving")
    assert not duty.record(d, T0 + timedelta(minutes=5), "driving")
    assert duty.record(d, T0 - timedelta(days=60), "rest")
    assert duty.record(d, T0 + timedelta(minutes=10), "break")
    assert [e.activity for e in d.duty_log] == ["rest", "driving", "break"]
    duty.prune(d, T0 + timedelta(days=40))
    assert [e.activity for e in d.duty_log] == ["break"]


# --------------------------------------------------------------------------- Zeitstempel


def test_event_time_uses_device_time_only_in_live() -> None:
    from app.tms.config import load_config
    from app.tms.operations import event_time

    now = datetime.now(LOCAL_TZ)
    snap = Snapshot(dataset=None, now=now, clock=RealClock(), config=load_config())  # type: ignore[arg-type]
    past = now - timedelta(minutes=40)
    assert event_time(snap, past) == past
    assert event_time(snap, now + timedelta(hours=2)) == now  # nicht in der Zukunft
    assert event_time(snap, now - timedelta(days=3)) == now - timedelta(hours=24)


# --------------------------------------------------------------------------- API (Demo)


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
    return {"Authorization": f"Bearer {body['token']}", "sid": body["principal"]["sid"]}


def test_duty_api_demo_flow(client: TestClient) -> None:
    dispatcher = demo(client)
    hd = {"Authorization": dispatcher["Authorization"]}
    client.post("/api/tms/sim", headers=hd, json={"action": "pause"})
    overview = client.get("/api/tms/overview", headers=hd).json()
    running = next(t for t in overview["tours"] if t["status"] == "in_progress")
    did = running["driver"]["id"]
    driver = demo(client, "driver", sid=dispatcher["sid"], driver_id=did)
    hdr = {"Authorization": driver["Authorization"]}

    r = client.get("/api/tms/driver/duty", headers=hdr)
    assert r.status_code == 200, r.text
    d = r.json()["duty"]
    assert d["simulated"] is True and d["timeline"] and d["activity"] in duty.ACTIVITIES
    assert {c["key"] for c in d["checks"]} >= {"drive_block", "drive_day", "drive_week", "work_day"}

    # Disposition sieht dieselbe Auswertung
    r = client.get(f"/api/tms/driver/duty?driver_id={did}", headers=hd)
    assert r.status_code == 200 and r.json()["duty"]["driver"]["id"] == did

    # Tätigkeit wählen
    r = client.post("/api/tms/driver/duty", headers=hdr, json={"activity": "break"})
    assert r.status_code == 200, r.text
    assert r.json()["duty"]["activity"] == "break"

    # Übernahme der Tour: simulierter Verlauf wird ins Protokoll geschrieben
    tours = client.get("/api/tms/driver/tours", headers=hdr).json()["tours"]
    view = next(t for t in tours if t["id"] == running["id"])
    nxt = next(s for s in view["stops"] if s["exec_status"] in ("open", "arrived"))
    action = "complete" if nxt["exec_status"] == "arrived" else "arrive"
    r = client.post(
        f"/api/tms/driver/tours/{running['id']}/stops/{nxt['id']}/{action}",
        headers=hdr,
        json={"at": "2020-01-01T00:00:00+01:00"},  # Gerätezeit wird in der Demo ignoriert
    )
    assert r.status_code == 200, r.text
    d = client.get("/api/tms/driver/duty", headers=hdr).json()["duty"]
    assert "simulated" in {x["source"] for x in d["timeline"]}
    assert d["activity_source"] == "tour" and d["activity"] in ("work", "driving")

    # Positionen gebündelt (Offline-Puffer), auch in falscher Reihenfolge
    r = client.post(
        f"/api/tms/driver/tours/{running['id']}/positions",
        headers=hdr,
        json={"points": [{"lat": 50.1, "lng": 8.6}, {"lat": 50.2, "lng": 8.7}]},
    )
    assert r.status_code == 200, r.text and r.json()["count"] == 2


def test_app_info_is_public(client: TestClient) -> None:
    r = client.get("/api/tms/app/info")
    assert r.status_code == 200
    assert r.json()["android"]["url"].endswith(".apk")
