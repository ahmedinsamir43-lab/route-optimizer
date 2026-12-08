"""Echtzeit-Demo: Uhr, Rund-um-die-Uhr-Betrieb, Sonntagsregel, Zeitfenster über Mitternacht."""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta

import pytest

from app.timeplan import LOCAL_TZ
from app.tms import duty
from app.tms.commands import TmsError
from app.tms.config import load_config
from app.tms.demo import (
    MIN_CONCURRENT_TOURS,
    ROSTER,
    SMALL_VEHICLE_CLASSES,
    TODAY_DEPARTURES,
    build_demo_dataset,
    local_dt,
    retime_open_orders,
    roster_slot,
    time_window,
    touches_sunday_ban,
)
from app.tms.domain import OrderStatus
from app.tms.live import evaluate
from app.tms.operations import sim_control
from app.tms.runtime import DemoManager, RealtimeDemoClock

WEEKDAY = date(2026, 3, 18)  # Mittwoch
SUNDAY = date(2026, 3, 22)


@pytest.fixture(scope="module")
def weekday():
    return build_demo_dataset(WEEKDAY)


@pytest.fixture(scope="module")
def sunday():
    return build_demo_dataset(SUNDAY)


def test_time_window_overnight() -> None:
    a, b = time_window(WEEKDAY, "06:00", "16:00")
    assert (b - a) == timedelta(hours=10) and a.date() == WEEKDAY
    a, b = time_window(WEEKDAY, "23:30", "09:30")
    assert (b - a) == timedelta(hours=10) and b.date() == WEEKDAY + timedelta(days=1)
    a, b = time_window(WEEKDAY, "00:00", "00:00")  # rund um die Uhr
    assert (b - a) == timedelta(hours=24)


@pytest.mark.parametrize("name", ["weekday", "sunday"])
def test_at_least_three_tours_around_the_clock(name: str, request: pytest.FixtureRequest) -> None:
    """Zu jeder Zeit des Tages sind mindestens MIN_CONCURRENT_TOURS Touren unterwegs, und keine
    Tour wird abgebrochen (auch nicht bei Panne)."""
    ds = request.getfixturevalue(name)
    cfg = load_config()
    t = local_dt(ds.day, "00:00")
    gaps = []
    while t < local_dt(ds.day + timedelta(days=1), "00:00"):
        running = [x for x in ds.tours.values() if x.planned_start <= t < x.planned_end]
        if len(running) < MIN_CONCURRENT_TOURS:
            gaps.append(f"{t:%H:%M} ({len(running)})")
        for x in running:
            if x.planned_start < t:
                assert evaluate(x, t, cfg).phase == "in_progress", x.number
        t += timedelta(minutes=30)
    assert not gaps, f"weniger als {MIN_CONCURRENT_TOURS} Touren um {gaps}"


def test_shift_contains_tour(weekday) -> None:
    for tour in weekday.tours.values():
        driver = weekday.drivers[tour.driver_id]
        start, end = time_window(weekday.day, driver.shift_start, driver.shift_end)
        if start > tour.planned_start:  # Schicht über Mitternacht am Vortag begonnen
            start, end = start - timedelta(days=1), end - timedelta(days=1)
        assert start <= tour.planned_start and tour.planned_end <= end, tour.number


def test_sunday_only_small_vehicles(sunday, weekday) -> None:
    # alle Touren, die sonntags zwischen 0 und 22 Uhr unterwegs sind (auch vom Samstagabend)
    classes = {
        sunday.vehicles[t.vehicle_id].type.license_class
        for t in sunday.tours.values()
        if touches_sunday_ban(t.planned_start, t.planned_end)
    }
    assert classes and classes <= set(SMALL_VEHICLE_CLASSES)
    weekday_classes = {
        weekday.vehicles[t.vehicle_id].type.license_class for t in weekday.tours.values()
    }
    assert weekday_classes - set(SMALL_VEHICLE_CLASSES), "werktags auch schwere Fahrzeuge"


def test_retime_open_orders(weekday) -> None:
    now = datetime(2026, 3, 18, 17, 7, tzinfo=LOCAL_TZ)
    ds = copy.copy(weekday)
    ds.orders = copy.deepcopy(weekday.orders)
    retime_open_orders(ds, now)
    pending = [
        o
        for o in ds.orders.values()
        if o.tour_id is None
        and o.status in (OrderStatus.NEW, OrderStatus.OPEN)
        and o.delivery_window is not None
        and o.delivery_window.start.date() == WEEKDAY
    ]
    assert pending
    for o in pending:
        assert o.delivery_window.start >= now + timedelta(hours=2)
        assert o.pickup_window.end <= o.delivery_window.start


def test_realtime_sandbox_clock() -> None:
    dm = DemoManager(load_config())
    sid, ws, created = dm.sandbox("x" * 20)
    assert created and sid == "x" * 20
    clock = ws.clock
    assert isinstance(clock, RealtimeDemoClock)
    assert clock.controllable is False and clock.simulated_time is False
    assert abs((clock.now() - datetime.now(LOCAL_TZ)).total_seconds()) < 5
    with pytest.raises(TmsError) as err:
        sim_control(clock, "speed", 10, None)
    assert err.value.status == 409
    # Zurücksetzen bleibt möglich und liefert wieder eine Echtzeit-Sandbox
    ws2 = dm.reset(sid)
    assert ws2 is not ws and isinstance(ws2.clock, RealtimeDemoClock)
    # offene Aufträge des Tages liegen nicht in der Vergangenheit
    for o in ws2.dataset.orders.values():
        if (
            o.tour_id is None
            and o.status in (OrderStatus.NEW, OrderStatus.OPEN)
            and o.delivery_window is not None
            and o.delivery_window.start.date() == ws2.dataset.day
        ):
            assert o.delivery_window.start > clock.now()


def test_roster_rules() -> None:
    """Rollierender Dienstplan: jede Abfahrt täglich besetzt, Ruhezeiten nach VO 561/2006."""
    drivers = len(ROSTER) // 7
    tour_end_h = 10  # konservativ: höchstens 8,5 h Tour zuzüglich Verspätung
    for depot, departures in TODAY_DEPARTURES.items():
        hours = [int(x[:2]) for x in departures]
        start = date(2026, 1, 5)
        for n in range(len(ROSTER) * 2):
            day = start + timedelta(days=n)
            slots = [roster_slot(i, day) for i in range(drivers)]
            assert sorted(x for x in slots if x is not None) == list(range(6)), (depot, day)
        for i in range(drivers):
            work = [
                (start + timedelta(days=n), roster_slot(i, start + timedelta(days=n)))
                for n in range(len(ROSTER) * 2)
            ]
            duties = [(d, s) for d, s in work if s is not None]
            for (d0, s0), (d1, s1) in zip(duties, duties[1:], strict=False):
                begin0 = datetime(d0.year, d0.month, d0.day, hours[s0])
                begin1 = datetime(d1.year, d1.month, d1.day, hours[s1])
                rest_h = (begin1 - begin0).total_seconds() / 3600 - tour_end_h
                if (d1 - d0).days == 1:
                    assert rest_h >= 11, (depot, i, d0)  # tägliche Ruhezeit (Art. 8 Abs. 2)
                else:
                    assert rest_h >= 45, (depot, i, d0)  # wöchentliche Ruhezeit (Art. 8 Abs. 6)
            run = 0
            for _, s in work:
                run = run + 1 if s is not None else 0
                assert run <= 5  # spätestens nach fünf Arbeitstagen frei


@pytest.mark.parametrize("day", [WEEKDAY, SUNDAY])
def test_simulated_duty_without_violations(day: date) -> None:
    """Simulierte Tätigkeiten (Historie und Tag) verletzen keine Lenk-, Ruhe- und Arbeitszeit."""
    ds = build_demo_dataset(day)
    tours = [*ds.history_tours, *ds.tours.values()]
    found = []
    for hour in range(0, 24, 4):
        now = local_dt(day, f"{hour:02d}:30")
        for d in ds.drivers.values():
            entries = [
                e
                for t in tours
                if t.driver_id == d.id and now - timedelta(days=15) <= t.planned_start <= now
                for e in duty.tour_entries(t, now)
            ]
            entries.sort(key=lambda e: e.at)
            found += [(d.name, hour, v) for v in duty.evaluate(entries, now)["violations"]]
    assert not found, found


def test_sandbox_rolls_over_to_next_day() -> None:
    """Tageswechsel: Die Sandbox bleibt erhalten (Kopplung, Änderungen) und übernimmt die
    Touren des neuen Tages; Übernacht-Touren bleiben im Lagebild sichtbar."""
    dm = DemoManager(load_config(), day=WEEKDAY)
    sid, ws, _ = dm.sandbox("r" * 20)
    driver = next(iter(ws.dataset.drivers.values()))
    driver.notes = "Notiz aus der Sandbox"
    overnight = [t.id for t in ws.dataset.tours.values() if t.service_date == WEEKDAY]
    nxt = WEEKDAY + timedelta(days=1)
    dm._fixed_day = nxt  # Tageswechsel simulieren
    sid2, ws2, created = dm.sandbox(sid)
    assert ws2 is ws and not created and ws.dataset.day == nxt
    assert ws.dataset.drivers[driver.id].notes == "Notiz aus der Sandbox"
    assert sum(1 for t in ws.dataset.tours.values() if t.service_date == nxt) >= 12
    # Touren vom Vorabend, die über Mitternacht laufen, gehören zum Lagebild des neuen Tages
    active = {t.id for t in ws.dataset.tours_active_on(nxt)}
    late = [i for i in overnight if ws.dataset.tours[i].planned_end > local_dt(nxt, "00:00")]
    assert late and set(late) <= active
    assert all(ws.dataset.tours[i].service_date == WEEKDAY for i in late)
    # Ruhetage des neuen Tages aus dem Dienstplan
    assert any(d.absence_on(nxt) for d in ws.dataset.drivers.values())


def test_after_midnight_overnight_tours_in_view(weekday) -> None:  # noqa: ANN001
    """Zwischen 0 und 6 Uhr laufen Touren vom Vorabend: Lagebild und Fahrer-App zeigen sie,
    zusammen mindestens MIN_CONCURRENT_TOURS laufende Touren."""
    from types import SimpleNamespace

    from app.tms.analytics import active_lives, today_lives
    from app.tms.operations import driver_tours

    ds = copy.deepcopy(weekday)
    snap = SimpleNamespace(dataset=ds, now=local_dt(WEEKDAY, "01:00"), config=load_config())
    lives = active_lives(snap)  # type: ignore[arg-type]
    running = [lv for lv in lives.values() if lv.phase == "in_progress"]
    assert len(running) >= MIN_CONCURRENT_TOURS
    late = [lv.tour for lv in running if lv.tour.service_date < WEEKDAY]
    assert late
    # Tageskennzahlen nach Einsatzdatum: ohne die Touren vom Vorabend
    assert not {t.id for t in late} & set(today_lives(snap))  # type: ignore[arg-type]
    assert late[0] in driver_tours(snap, late[0].driver_id)  # type: ignore[arg-type]
