"""Tests des TMS-Fundaments: Datenkonsistenz, Live-Auswertung, Kennzahlen, Schnittstellen."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.tms import config as tms_config
from app.tms.analytics import compute_kpis, daily_stats, finance, period_range, today_lives
from app.tms.demo import build_demo_dataset, local_dt
from app.tms.domain import (
    InvalidTransition,
    LiveState,
    OrderStatus,
    Scenario,
    check_transition,
)
from app.tms.live import evaluate
from app.tms.runtime import Runtime, set_runtime

DAY = date(2026, 12, 4)  # Freitag


@pytest.fixture(scope="module")
def runtime() -> Runtime:
    rt = Runtime(day=DAY)
    rt.snapshot()
    return rt


@pytest.fixture(scope="module")
def dataset(runtime: Runtime):  # noqa: ANN201
    return runtime.snapshot().dataset


def test_dataset_size(dataset) -> None:  # noqa: ANN001
    assert len(dataset.depots) == 2
    assert len(dataset.vehicles) == 14
    # je Depot neun Schichtfahrer im rollierenden Dienstplan und ein Springer
    assert len(dataset.drivers) == 20
    # Schichtbetrieb: sechs Abfahrten je Depot, dazu Touren vom Vorabend über Mitternacht
    today = [t for t in dataset.tours.values() if t.planned_start.date() == DAY]
    overnight = [t for t in dataset.tours.values() if t.planned_start.date() < DAY]
    assert len(today) >= 12 and overnight
    assert len(dataset.orders) == sum(len(t.stops) - 2 for t in dataset.tours.values()) + 12
    assert dataset.source == "demo"
    assert len(dataset.history_tours) > 100


def test_referential_integrity(dataset) -> None:  # noqa: ANN001
    for tour in dataset.all_tours():
        assert tour.driver_id in dataset.drivers
        assert tour.vehicle_id in dataset.vehicles
        assert tour.depot_id in dataset.depots
        assert tour.stops[0].kind == "depot_start" and tour.stops[-1].kind == "depot_end"
        for stop in tour.stops[1:-1]:
            order = dataset.order(stop.order_id)
            assert order.tour_id == tour.id
            assert order.customer_id in dataset.customers
            assert stop.window is not None
            assert stop.window.start < stop.window.end
    for order in dataset.orders.values():
        if order.tour_id:
            assert order.tour_id in dataset.tours
        else:
            assert order.status in (OrderStatus.NEW, OrderStatus.OPEN, OrderStatus.CANCELLED)


def test_capacity_and_license(dataset) -> None:  # noqa: ANN001
    for tour in dataset.all_tours():
        vehicle = dataset.vehicles[tour.vehicle_id]
        driver = dataset.drivers[tour.driver_id]
        assert tour.load_pallets <= vehicle.type.pallets
        assert tour.load_weight_kg <= vehicle.type.payload_kg
        assert vehicle.type.license_class in driver.license_classes


def test_no_overlap_per_driver_and_vehicle(dataset) -> None:  # noqa: ANN001
    """Fahrer: mindestens 11 h Ruhezeit zwischen zwei Touren (§ 5 ArbZG); Fahrzeug: keine
    Überschneidung."""
    for key, gap in (("driver_id", timedelta(hours=11)), ("vehicle_id", timedelta(0))):
        by: dict[str, list] = {}
        for t in dataset.tours.values():
            by.setdefault(getattr(t, key), []).append(t)
        for tours in by.values():
            tours.sort(key=lambda t: t.planned_start)
            for a, b in zip(tours, tours[1:], strict=False):
                assert b.planned_start - a.planned_end >= gap, (a.number, b.number)


def test_deterministic() -> None:
    a = build_demo_dataset(DAY)
    b = build_demo_dataset(DAY)
    assert [t.id for t in a.tours.values()] == [t.id for t in b.tours.values()]
    assert [t.distance_km for t in a.tours.values()] == [t.distance_km for t in b.tours.values()]


def test_optimized_never_longer_than_reference(dataset) -> None:  # noqa: ANN001
    for tour in dataset.all_tours():
        assert tour.distance_km <= tour.reference_distance_km + 0.01
    total = sum(t.reference_distance_km - t.distance_km for t in dataset.tours.values())
    assert total > 0


def test_planned_breaks_follow_eu_rule(dataset) -> None:  # noqa: ANN001
    long_tours = [t for t in dataset.all_tours() if t.drive_minutes > 270]
    for tour in long_tours:
        assert tour.breaks, tour.id
        assert all(b.minutes == 45 for b in tour.breaks)


def test_live_phases(dataset, runtime) -> None:  # noqa: ANN001
    cfg = runtime.config
    tour = next(iter(dataset.tours.values()))
    tour = tour.model_copy(update={"scenario": Scenario()})
    before = evaluate(tour, tour.planned_start - timedelta(minutes=5), cfg)
    assert before.phase == "planned" and before.state == LiveState.PLANNED
    assert before.position == (tour.stops[0].location.lat, tour.stops[0].location.lng)
    after = evaluate(tour, tour.planned_end + timedelta(minutes=5), cfg)
    assert after.phase == "completed" and after.state == LiveState.ON_TIME
    assert all(s.state == "done" for s in after.stops)
    progress = [
        evaluate(tour, tour.planned_start + timedelta(minutes=m), cfg).progress
        for m in range(0, int((tour.planned_end - tour.planned_start).total_seconds() / 60), 20)
    ]
    assert progress == sorted(progress)


def test_delay_scenario(dataset, runtime) -> None:  # noqa: ANN001
    cfg = runtime.config
    tour = next(iter(dataset.tours.values())).model_copy(
        update={"scenario": Scenario(kind="delay", final_delay_minutes=40)}
    )
    done = evaluate(tour, tour.planned_end + timedelta(hours=2), cfg)
    assert done.phase == "completed"
    assert done.delay_minutes == pytest.approx(40, abs=0.5)
    duration = tour.planned_end - tour.planned_start
    mid = evaluate(tour, tour.planned_start + duration * 0.9, cfg)
    assert mid.phase == "in_progress"
    assert 25 < mid.delay_minutes < 40
    open_stops = [s for s in mid.stops if s.state == "open"]
    for s in open_stops:
        expected = s.planned_arrival + timedelta(minutes=mid.delay_minutes)
        assert abs((s.arrival - expected).total_seconds()) < 6


def test_breakdown_and_gps_scenarios(dataset, runtime) -> None:  # noqa: ANN001
    cfg = runtime.config
    base = next(t for t in dataset.tours.values() if len(t.stops) >= 4)
    duration = base.planned_end - base.planned_start
    broken = base.model_copy(
        update={"scenario": Scenario(kind="breakdown", event_at_share=0.3, event_minutes=60)}
    )
    # Panne: Fahrzeug steht, Tour bleibt in Ausführung (kein Abbruch), Weiterfahrt geplant
    standing = evaluate(broken, base.planned_start + duration * 0.3 + timedelta(minutes=20), cfg)
    assert standing.phase == "in_progress" and standing.state == LiveState.CRITICAL
    assert "breakdown" in standing.events and standing.resume_at is not None
    assert standing.eta_end is not None
    assert all(s.state in ("done", "current", "open") for s in standing.stops)
    later = evaluate(broken, standing.resume_at + timedelta(minutes=30), cfg)
    assert later.phase == "in_progress" and "breakdown" not in later.events
    assert later.progress > standing.progress
    done = evaluate(broken, base.planned_end + timedelta(hours=2), cfg)
    assert done.phase == "completed"
    assert done.delay_minutes == pytest.approx(60, abs=0.5)
    lost = base.model_copy(update={"scenario": Scenario(kind="gps_lost", event_at_share=0.3)})
    live = evaluate(lost, base.planned_start + duration * 0.7, cfg)
    assert not live.gps_ok and live.state == LiveState.NO_SIGNAL
    assert live.last_update is not None and live.last_update < live.at


def test_unplanned_stop(dataset, runtime) -> None:  # noqa: ANN001
    cfg = runtime.config
    base = next(iter(dataset.tours.values()))
    tour = base.model_copy(
        update={"scenario": Scenario(kind="unplanned_stop", event_at_share=0.5, event_minutes=30)}
    )
    duration = base.planned_end - base.planned_start
    at_stop = base.planned_start + duration * 0.5 + timedelta(minutes=10)
    a = evaluate(tour, at_stop, cfg)
    b = evaluate(tour, at_stop + timedelta(minutes=10), cfg)
    assert a.position == b.position
    done = evaluate(tour, base.planned_end + timedelta(hours=1), cfg)
    assert done.delay_minutes == pytest.approx(30, abs=0.5)


def test_kpis_are_consistent_with_data(runtime) -> None:  # noqa: ANN001
    snap = runtime.snapshot()
    snap.clock.set_time(local_dt(DAY, "11:00"))
    snap = runtime.snapshot()
    lives = {k: v for k, v in today_lives(snap).items() if v.tour.status != "draft"}
    stats = daily_stats(snap)
    kpis = {k["id"]: k for k in compute_kpis(snap, lives, stats)}
    active = [lv for lv in lives.values() if lv.phase in ("in_progress", "aborted")]
    assert kpis["active_tours"]["value"] == len(active)
    assert kpis["active_vehicles"]["value"] == len(active)
    critical = sorted(lv.tour.id for lv in active if lv.state == LiveState.CRITICAL)
    assert sorted(kpis["critical_tours"]["context"]["tour_ids"]) == critical
    otd = kpis["on_time_delivery"]["value"]
    assert otd is None or 0 <= otd <= 100
    # Kennzahlen des Tages: Touren mit Abfahrt am Tag (Touren vom Vorabend zählen zum Vortag)
    saved = sum(
        t.reference_distance_km - t.distance_km
        for t in snap.dataset.tours.values()
        if t.planned_start.date() == DAY
    )
    assert kpis["saved_km"]["value"] == pytest.approx(saved, abs=0.01)
    assert len(kpis["on_time_delivery"]["sparkline"]) == 14


def test_finance_totals(runtime) -> None:  # noqa: ANN001
    snap = runtime.snapshot()
    stats = daily_stats(snap)
    first, last = period_range("week", DAY, None, None)
    assert first == date(2026, 11, 30) and last == DAY
    result = finance(snap, stats, first, last)
    assert result["costs"]["total"] == pytest.approx(
        sum(s["cost"] for s in result["series"]), abs=0.05
    )
    assert result["contribution_margin"] == pytest.approx(
        result["revenue"] - result["costs"]["total"], abs=0.05
    )
    parts = result["costs"]
    assert parts["total"] == pytest.approx(
        parts["fuel"] + parts["labor"] + parts["toll"] + parts["vehicle"], abs=0.1
    )
    with pytest.raises(ValueError):
        period_range("custom", DAY, DAY, DAY - timedelta(days=2))


def test_order_transitions() -> None:
    check_transition(OrderStatus.NEW, OrderStatus.OPEN)
    check_transition(OrderStatus.IN_TRANSIT, OrderStatus.DELIVERED)
    with pytest.raises(InvalidTransition):
        check_transition(OrderStatus.DELIVERED, OrderStatus.OPEN)
    with pytest.raises(InvalidTransition):
        check_transition(OrderStatus.NEW, OrderStatus.DELIVERED)


def test_config_override(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    path = tmp_path / "tms.json"
    path.write_text(json.dumps({"fuel_price_eur_per_l": 2.0, "unknown": 1}))
    monkeypatch.setenv("TMS_CONFIG_FILE", str(path))
    tms_config.load_config.cache_clear()
    try:
        assert tms_config.load_config().fuel_price_eur_per_l == 2.0
    finally:
        monkeypatch.delenv("TMS_CONFIG_FILE")
        tms_config.load_config.cache_clear()


@pytest.fixture
def api(runtime: Runtime, monkeypatch):  # noqa: ANN001, ANN201
    monkeypatch.setenv("TMS_PREWARM", "0")
    set_runtime(runtime)
    import main

    with TestClient(main.app) as client:
        token = client.post("/api/tms/auth/demo", json={"role": "admin"}).json()["token"]
        client.headers["Authorization"] = f"Bearer {token}"
        yield client
    set_runtime(None)


def test_api_requires_login(runtime: Runtime) -> None:
    set_runtime(runtime)
    import main

    client = TestClient(main.app)
    assert client.get("/api/tms/overview").status_code == 401
    bad = {"Authorization": "Bearer abc.def"}
    assert client.get("/api/tms/overview", headers=bad).status_code == 401
    set_runtime(None)


def test_api_overview(api) -> None:  # noqa: ANN001
    r = api.get("/api/tms/overview")
    assert r.status_code == 200
    body = r.json()
    assert body["meta"]["source"] == "demo" and body["meta"]["simulated"] is True
    assert len(body["vehicles"]) == 14 and len(body["drivers"]) == 20
    assert {k["id"] for k in body["kpis"]} >= {"on_time_delivery", "critical_tours"}
    tour_id = body["tours"][0]["id"]
    detail = api.get(f"/api/tms/tours/{tour_id}")
    assert detail.status_code == 200
    assert detail.json()["tour"]["optimizer"].startswith("OR-Tools")
    assert api.get("/api/tms/tours/unbekannt").status_code == 404


def test_api_finance_and_lists(api) -> None:  # noqa: ANN001
    assert api.get("/api/tms/finance?period=month").status_code == 200
    r = api.get("/api/tms/finance?period=custom&from=2026-12-03&to=2026-12-01")
    assert r.status_code == 422
    assert len(api.get("/api/tms/orders").json()["orders"]) >= 39
    for path in ("customers", "vehicles", "drivers", "depots", "incidents", "proposals"):
        assert api.get(f"/api/tms/{path}").status_code == 200, path
    analytics = api.get("/api/tms/analytics?period=month").json()
    assert analytics["by_depot"] and analytics["by_customer"] and analytics["series"]
