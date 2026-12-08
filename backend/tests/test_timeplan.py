"""Zeitplan: Zeitfenster, Lenkzeitunterbrechung, Schichtgrenze, Verkehrsprofil, Planung."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.costs import CostParameters, TravelMatrix
from app.models import OptimizationMode, Stop
from app.planning import plan_route
from app.timeplan import (
    LOCAL_TZ,
    SpeedProfile,
    TimeConfig,
    Window,
    simulate,
    time_dependent_transits,
    window_seconds,
)

START = datetime(2026, 12, 1, 7, 0, tzinfo=LOCAL_TZ)  # Dienstag
H = 3600
MIN = 60


def _config(windows=None, n=3, **kwargs) -> TimeConfig:
    windows = windows or [Window(None, None)] * n
    return TimeConfig(start=START, windows=windows, **kwargs)


def test_break_inserted_exactly_after_four_and_a_half_hours_of_driving() -> None:
    # 0 -> 1: 3 h, 1 -> 2: 3 h; Bedienung 30 min an 1 unterbricht die Lenkzeit nicht
    dur = [[0, 3 * H, 6 * H], [3 * H, 0, 3 * H], [6 * H, 3 * H, 0]]
    s = simulate([0, 1, 2], dur, [0, 30, 0], _config())
    assert len(s.breaks) == 1
    brk = s.breaks[0]
    assert brk.after_position == 1  # auf dem Abschnitt nach Stopp 1
    # 3 h + 30 min Bedienung + 1,5 h Fahrt = Pause ab 12:00
    assert brk.start == datetime(2026, 12, 1, 12, 0, tzinfo=LOCAL_TZ)
    assert s.break_s == 45 * MIN and s.driving_s == 6 * H
    assert s.shift_s == 6 * H + 30 * MIN + 45 * MIN
    assert s.paid_s == s.shift_s - 45 * MIN  # Ruhepausen unbezahlt


def test_no_break_when_disabled_or_short() -> None:
    dur = [[0, 2 * H, 4 * H], [2 * H, 0, 2 * H], [4 * H, 2 * H, 0]]
    assert simulate([0, 1, 2], dur, [0, 0, 0], _config()).breaks == []
    long = [[0, 5 * H, 0], [5 * H, 0, 0], [0, 0, 0]]
    s = simulate([0, 1], long, [0, 0], _config(n=2, breaks_enabled=False))
    assert s.breaks == []


def test_waiting_for_window_and_long_wait_counts_as_break() -> None:
    windows = [Window(None, None), Window(window_seconds(START, "12:00"), None), Window(None, None)]
    dur = [[0, 4 * H, 0], [4 * H, 0, 2 * H], [0, 2 * H, 0]]
    s = simulate([0, 1, 2], dur, [0, 0, 0], _config(windows))
    assert s.stops[1].wait_s == 1 * H  # Ankunft 11:00, Fenster ab 12:00
    # 4 h + 2 h Lenkzeit, aber 1 h Wartezeit gilt als Unterbrechung -> keine Pause
    assert s.breaks == [] and s.waiting_s == H


def test_late_arrival_is_a_window_violation() -> None:
    windows = [Window(None, None), Window(None, window_seconds(START, "08:00")), Window(None, None)]
    dur = [[0, 2 * H, 0], [2 * H, 0, H], [0, H, 0]]
    s = simulate([0, 1, 2], dur, [0, 0, 0], _config(windows))
    assert s.window_violations == 1 and s.stops[1].late_s == H


def test_shift_and_daily_driving_limits() -> None:
    dur = [[0, 5 * H, 0], [5 * H, 0, 5 * H], [0, 5 * H, 0]]
    s = simulate([0, 1, 2], dur, [0, 0, 0], _config(max_shift_s=10 * H))
    assert s.shift_exceeded  # 10 h Fahrt + 2 Pausen
    assert s.driving_limit_exceeded  # > 9 h Lenkzeit


def test_speed_profile_scales_travel_times_by_time_of_day() -> None:
    profile = SpeedProfile()
    rush = datetime(2026, 12, 1, 8, 0, tzinfo=LOCAL_TZ)
    night = datetime(2026, 12, 1, 3, 0, tzinfo=LOCAL_TZ)
    sunday = datetime(2026, 12, 6, 8, 0, tzinfo=LOCAL_TZ)
    assert profile.factor(rush) == pytest.approx(1.35)
    assert profile.factor(night) == pytest.approx(1.0)
    assert profile.factor(sunday) < profile.factor(rush)
    half = datetime(2026, 12, 1, 6, 30, tzinfo=LOCAL_TZ)
    assert profile.factor(half) == pytest.approx((1.10 + 1.30) / 2)
    # Matrix ohne Verkehr (Freifluss): Faktor direkt; mit Verkehr zu t0: relativ zu f(t0)
    free = _config(profile=profile)
    assert free.travel_seconds(1000, rush) == 1350
    live = _config(profile=profile, base_departure=night, base_traffic_aware=True)
    assert live.travel_seconds(1000, rush) == 1350
    live_rush = _config(profile=profile, base_departure=rush, base_traffic_aware=True)
    assert live_rush.travel_seconds(1000, night) == round(1000 / 1.35)


def test_time_dependent_transits_use_departure_of_origin() -> None:
    cfg = _config(profile=SpeedProfile())
    dur = [[0, 600], [600, 0]]
    transits = time_dependent_transits(
        dur, [10, 0], cfg, {0: datetime(2026, 12, 1, 3, 0, tzinfo=LOCAL_TZ)}
    )
    assert transits[0][1] == 600 + 600  # 10 min Bedienung + Nachtfahrt (Faktor 1)


def _line_matrix(km: list[float]) -> TravelMatrix:
    n = len(km)
    dist = [[round(abs(km[i] - km[j]) * 1000) for j in range(n)] for i in range(n)]
    dur = [[round(abs(km[i] - km[j]) * 60) for j in range(n)] for i in range(n)]  # 60 km/h
    return TravelMatrix(dist, dur, [[True] * n for _ in range(n)])


PARAMS = CostParameters(7.5, 1.75, 25.0)


def test_plan_respects_hard_window_against_distance_optimum() -> None:
    km = [0, 30, 10, 40, 50]
    stops = [
        Stop(address=f"S{k}", service_time_minutes=15 if 0 < i < len(km) - 1 else 0)
        for i, k in enumerate(km)
    ]
    # Kunde bei km 40 nur bis 07:50 -> muss zuerst angefahren werden
    stops[3] = Stop(address="S40", service_time_minutes=15, time_window_end="07:50")
    windows = [Window(window_seconds(START, s.time_window_start),
                      window_seconds(START, s.time_window_end)) for s in stops]  # fmt: skip
    cfg = _config(windows, n=5)
    original, best = plan_route(_line_matrix(km), stops, PARAMS, OptimizationMode.DISTANCE, cfg)
    assert best.order[1] == 3
    assert best.summary.timeplan.window_violations == 0
    assert original.summary.timeplan.window_violations == 1  # Eingabereihenfolge zu spät
    assert best.notes == []


def test_plan_reports_infeasible_windows() -> None:
    km = [0, 30, 40, 50]
    stops = [
        Stop(address="A"),
        Stop(address="B", time_window_end="07:10"),
        Stop(address="C", time_window_end="07:10"),
        Stop(address="D"),
    ]
    windows = [Window(None, window_seconds(START, s.time_window_end)) for s in stops]
    _, best = plan_route(
        _line_matrix(km), stops, PARAMS, OptimizationMode.TIME, _config(windows, n=4)
    )
    assert best.summary.timeplan.window_violations >= 1
    assert any("nicht einhaltbar" in note for note in best.notes)


def test_plan_without_restrictions_matches_plain_optimum() -> None:
    km = [0, 30, 10, 40, 20, 50]
    stops = [Stop(address=str(k)) for k in km]
    _, best = plan_route(_line_matrix(km), stops, PARAMS, OptimizationMode.DISTANCE, _config(n=6))
    assert best.order == [0, 2, 4, 1, 3, 5]
    assert best.summary.distance_km == pytest.approx(50.0)


def test_work_limit_inserts_rest_break_before_leg() -> None:
    """§ 4 ArbZG: Arbeit (Lenken, Service) bis zur Pause begrenzt, auch unter 4,5 h Lenkzeit."""
    dur = [[0, 1 * H, 0, 0], [1 * H, 0, 1 * H, 0], [0, 1 * H, 0, 1 * H], [0, 0, 1 * H, 0]]
    service = [60, 90, 90, 0]  # Beladen 1 h, je 1,5 h Entladen
    s = simulate([0, 1, 2, 3], dur, service, _config(n=4, work_limit_s=315 * MIN))
    # 1 h + 1 h + 1,5 h + 1 h + 1,5 h = 6 h > 5:15 h -> Pause vor der Fahrt zu Stopp 2
    assert len(s.breaks) == 1 and s.breaks[0].after_position == 1
    assert s.breaks[0].start == datetime(2026, 12, 1, 10, 30, tzinfo=LOCAL_TZ)
    # ohne Grenze (Standard) keine Pause: Lenkzeit insgesamt nur 3 h
    assert simulate([0, 1, 2, 3], dur, service, _config(n=4)).breaks == []
