"""Echtzeit-Demo: Uhr, Rund-um-die-Uhr-Betrieb, Sonntagsregel, Zeitfenster über Mitternacht."""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta

import pytest

from app.timeplan import LOCAL_TZ
from app.tms.commands import TmsError
from app.tms.config import load_config
from app.tms.demo import (
    SMALL_VEHICLE_CLASSES,
    build_demo_dataset,
    local_dt,
    retime_open_orders,
    time_window,
)
from app.tms.domain import OrderStatus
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
def test_tours_cover_whole_day(name: str, request: pytest.FixtureRequest) -> None:
    ds = request.getfixturevalue(name)
    t = local_dt(ds.day, "00:00")
    gaps = []
    while t < local_dt(ds.day + timedelta(days=1), "00:00"):
        if not any(x.planned_start <= t < x.planned_end for x in ds.tours.values()):
            gaps.append(f"{t:%H:%M}")
        t += timedelta(minutes=15)
    assert not gaps, f"keine laufende Tour um {gaps}"


def test_shift_contains_tour(weekday) -> None:
    for tour in weekday.tours.values():
        driver = weekday.drivers[tour.driver_id]
        start, end = time_window(weekday.day, driver.shift_start, driver.shift_end)
        if start > tour.planned_start:  # Schicht über Mitternacht am Vortag begonnen
            start, end = start - timedelta(days=1), end - timedelta(days=1)
        assert start <= tour.planned_start and tour.planned_end <= end, tour.number


def test_sunday_only_small_vehicles(sunday, weekday) -> None:
    classes = {sunday.vehicles[t.vehicle_id].type.license_class for t in sunday.tours.values()}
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
