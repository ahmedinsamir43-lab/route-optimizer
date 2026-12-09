"""Prognose laufender Touren: Restplan ab GPS-Position, Mehrkosten, Tagesgrenzen."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app.timeplan import TimeConfig, Window, simulate
from app.tms.config import load_config
from app.tms.demo import build_demo_dataset, local_dt
from app.tms.domain import Tour
from app.tms.execution import add_ping, evaluate_tour, take_over
from app.tms.geo import lerp

DAY = date(2026, 3, 18)
FAR_AWAY = (51.866, 12.646)  # Lutherstadt Wittenberg, weit abseits der Rhein-Main-Touren


@pytest.fixture(scope="module")
def running() -> tuple[Tour, datetime]:
    """Übernommene Tour (Fahrer-App) unterwegs zu einem Stopp, danach mindestens zwei weitere."""
    cfg = load_config()
    ds = build_demo_dataset(DAY)
    for hour in range(6, 22):
        at = local_dt(ds.day, f"{hour:02d}:05")
        for tour in sorted(ds.tours.values(), key=lambda x: x.id):
            if tour.scenario.kind != "normal" or not tour.planned_start < at < tour.planned_end:
                continue
            live = evaluate_tour(tour, at, cfg)
            nxt = live.next_stop
            if live.activity != "driving" or nxt is None or nxt == 0:
                continue
            if len(tour.stops) - nxt < 3:
                continue
            t = tour.model_copy(deep=True)
            take_over(t, at, cfg)
            return t, at
    raise AssertionError("keine geeignete Tour im Demodatenbestand")


def _with_ping(tour: Tour, at: datetime, point: tuple[float, float]) -> Tour:
    t = tour.model_copy(deep=True)
    add_ping(t, at, point[0], point[1], "driver_app")
    return t


def test_far_off_route_recomputes_rest_plan(running: tuple[Tour, datetime]) -> None:
    tour, at = running
    cfg = load_config()
    base = evaluate_tour(tour, at + timedelta(minutes=1), cfg)
    live = evaluate_tour(_with_ping(tour, at, FAR_AWAY), at + timedelta(minutes=1), cfg)
    fc = live.forecast
    assert fc is not None and fc.source == "gps"
    assert "off_route" in live.events and live.state.value == "critical"
    # Restroute beginnt an der GPS-Position und führt über alle offenen Stopps
    open_stops = [s for s in live.stops if s.state == "open"]
    assert fc.path[0] == pytest.approx(FAR_AWAY)
    assert len(fc.path) == len(open_stops) + 1
    # ETA aller offenen Stopps neu berechnet, Planzeiten unverändert
    before = {s.sequence: s for s in base.stops}
    for s in open_stops:
        b = before[s.sequence]
        assert s.planned_arrival == b.planned_arrival
        assert s.arrival is not None and b.arrival is not None
        assert s.arrival > b.arrival + timedelta(minutes=60)
        assert s.delay_minutes == pytest.approx(
            (s.arrival - s.planned_arrival).total_seconds() / 60, abs=0.1
        )
    assert live.eta_end is not None and base.eta_end is not None
    assert fc.end_delay_minutes > 60
    # Mehrstrecke und Mehrkosten (Kraftstoff, Personal)
    assert fc.extra_km > 300 and fc.extra_cost is not None
    assert fc.extra_cost.fuel_eur > 0 and fc.extra_cost.labor_eur > 0
    assert fc.extra_cost.total_eur == pytest.approx(
        live.estimated_cost.total_eur - tour.planned_cost.total_eur, abs=0.02
    )
    assert fc.extra_work_minutes > 0
    # Fahrzeugkosten: nur der streckenabhängige Anteil wächst mit der Mehrstrecke
    assert tour.vehicle_fixed_eur is not None and tour.vehicle_fixed_eur > 0
    variable = tour.planned_cost.vehicle_eur - tour.vehicle_fixed_eur
    assert fc.extra_cost.vehicle_eur == pytest.approx(
        variable * fc.extra_km / tour.distance_km, abs=0.05
    )


def test_far_off_route_flags_duty_overrun(running: tuple[Tour, datetime]) -> None:
    tour, at = running
    cfg = load_config()
    live = evaluate_tour(_with_ping(tour, at, FAR_AWAY), at + timedelta(minutes=1), cfg)
    fc = live.forecast
    assert fc is not None
    checks = {c.key: c for c in fc.checks}
    assert set(checks) == {"drive", "work", "shift"}
    assert fc.state == "violation" and "duty_overrun" in live.events
    assert any(c.state == "violation" and c.minutes > c.limit for c in fc.checks)
    # Pausen werden in der Restplanung eingefügt (Lenkzeitgrenze der Planung)
    assert fc.breaks and all(m == 45 for _, m in fc.breaks)


def test_on_route_position_keeps_plan(running: tuple[Tour, datetime]) -> None:
    """GPS-Position auf der Planstrecke: keine Mehrstrecke, keine Grenzwertmeldung."""
    tour, at = running
    cfg = load_config()
    base = evaluate_tour(tour, at, cfg)
    nxt = base.next_stop
    assert nxt is not None
    prev, stop = tour.stops[nxt - 1], tour.stops[nxt]
    left = prev.actual_departure or at
    share = min(0.95, (at - left).total_seconds() / 60 / max(1.0, stop.drive_minutes_from_prev))
    point = lerp(
        (prev.location.lat, prev.location.lng), (stop.location.lat, stop.location.lng), share
    )
    live = evaluate_tour(_with_ping(tour, at, point), at, cfg)
    fc = live.forecast
    assert fc is not None and fc.source == "gps"
    assert fc.extra_km < 1.0 and fc.state == "ok"
    assert "off_route" not in live.events and "duty_overrun" not in live.events
    eta, planned = live.stops[nxt].arrival, base.stops[nxt].arrival
    assert eta is not None and planned is not None
    assert abs((eta - planned).total_seconds()) < 15 * 60


def test_simulated_demo_has_no_false_duty_alarms() -> None:
    cfg = load_config()
    ds = build_demo_dataset(DAY)
    seen = 0
    for hour in range(0, 24, 2):
        at = local_dt(ds.day, f"{hour:02d}:10")
        for tour in ds.tours.values():
            live = evaluate_tour(tour, at, cfg)
            if live.forecast is None:
                continue
            seen += 1
            assert live.forecast.state == "ok", (tour.number, live.forecast.checks)
            assert "duty_overrun" not in live.events
    assert seen > 20


def test_long_leg_does_not_trigger_pointless_pre_break() -> None:
    """Ein Abschnitt länger als der Arbeitsblock wird über die Lenkzeitgrenze unterbrochen."""
    start = datetime(2026, 3, 18, 0, 0, tzinfo=local_dt(DAY, "00:00").tzinfo)
    duration = [[0, 330 * 60], [0, 0]]
    cfg = TimeConfig(
        start=start,
        windows=[Window(None, None)] * 2,
        drive_limit_s=240 * 60,
        work_limit_s=315 * 60,
        initial_drive_s=30 * 60,
        initial_work_s=60 * 60,
        max_shift_s=None,
    )
    schedule = simulate([0, 1], duration, [0.0, 15.0], cfg)
    assert len(schedule.breaks) == 1
    assert schedule.breaks[0].start == start + timedelta(minutes=210)


def test_reroute_when_gps_left_arrived_stop() -> None:
    """Stopp noch als „angekommen“ gemeldet, GPS weit entfernt: Restplan ab GPS-Position."""
    cfg = load_config()
    ds = build_demo_dataset(DAY)
    for tour in sorted(ds.tours.values(), key=lambda x: x.id):
        at = tour.planned_start + timedelta(minutes=5)  # Beladung am Depot
        t = tour.model_copy(deep=True)
        take_over(t, at, cfg)
        if t.stops[0].exec_status != "arrived":
            continue
        base = evaluate_tour(t, at, cfg)
        add_ping(t, at, FAR_AWAY[0], FAR_AWAY[1], "driver_app")
        live = evaluate_tour(t, at + timedelta(minutes=1), cfg)
        assert live.forecast is not None and live.forecast.source == "gps"
        assert "departure_unconfirmed" in live.events and live.state.value == "critical"
        assert live.activity == "driving"
        nxt = live.stops[1]
        assert nxt.arrival is not None and base.stops[1].arrival is not None
        assert nxt.arrival > base.stops[1].arrival + timedelta(hours=1)
        # dieselbe Position nahe am Depot: kein Neuberechnen, Beladung läuft weiter
        near = tour.model_copy(deep=True)
        take_over(near, at, cfg)
        depot = near.stops[0].location
        add_ping(near, at, depot.lat + 0.001, depot.lng, "driver_app")
        calm = evaluate_tour(near, at + timedelta(minutes=1), cfg)
        assert "departure_unconfirmed" not in calm.events and calm.activity == "loading"
        return
    raise AssertionError("keine Tour mit laufender Beladung gefunden")
