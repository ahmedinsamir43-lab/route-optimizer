"""Tourausführung: Ist-Zustand aus Simulation oder Rückmeldungen, Einfrieren, Fahreraktionen.

Drei Auswertungsarten liefern dieselbe Struktur (``TourLive``):

1. **Simuliert** (Demo, ``execution.mode == "simulated"``): Verlauf aus dem Szenario der
   Tour (``live.evaluate``).
2. **Simuliert, fortgesetzt**: Nach einer Planänderung oder Szenario-Auslösung werden die
   erledigten Stopps als Ist-Zeiten eingefroren; der Rest wird ab der damaligen Position
   simuliert (``SimResume``). Verspätungen bleiben gegen die verbindlichen Planzeiten
   gemessen.
3. **Gemeldet** (Betrieb, ``execution.mode == "reported"``): Ist-Zeiten aus der
   Fahrer-App bzw. Telematik, Prognose der offenen Stopps aus dem letzten Ereignis,
   letzter Position und den Planfahrzeiten.

Lenkzeiten sind in allen Fällen Schätzungen (keine Tachographendaten).
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta

from ..timeplan import TimeConfig, Window, simulate
from .config import TmsConfig
from .domain import (
    ACTIVE_TOUR_STATUSES,
    RELEASED_STATUSES,
    CostBreakdown,
    LatLng,
    Location,
    Order,
    OrderStatus,
    PositionPing,
    ResumeStop,
    Scenario,
    SimResume,
    StatusChange,
    Tour,
    TourStatus,
    TourStop,
    VehicleType,
)
from .geo import haversine_km, lerp
from .live import (
    DAILY_DRIVE_LIMIT_MIN,
    DRIVE_BLOCK_LIMIT_MIN,
    DRIVER_STATUS_BY_ACTIVITY,
    DutyCheck,
    Forecast,
    Point,
    StopState,
    TourLive,
    classify,
    estimate_cost,
    evaluate,
    window_state,
)
from .planning import PLAN_DRIVE_LIMIT_MINUTES, PLAN_WORK_LIMIT_MINUTES, PlanStop, plan_tour

DONE = ("done", "failed", "transferred")
MAX_PINGS = 300
STANDSTILL_MINUTES = 20.0
STANDSTILL_RADIUS_KM = 0.3
NOT_STARTED_GRACE_MIN = 15.0
STOP_RADIUS_KM = 3.0  # GPS-Abstand, ab dem ein „angekommener“ Stopp als verlassen gilt

# Tagesgrenzen für die Prognose (Minuten): (Hinweis ab, Verstoß über)
DRIVE_DAY_WARN, DRIVE_DAY_LIMIT = 540.0, 600.0  # Art. 6 Abs. 1 VO (EG) 561/2006: 9 h / 10 h
WORK_DAY_WARN, WORK_DAY_LIMIT = 570.0, 600.0  # § 3, § 21a ArbZG: höchstens 10 h
SHIFT_WARN, SHIFT_LIMIT = 780.0, 900.0  # Art. 8: 11 h (reduziert 9 h) Ruhe binnen 24 h


class ExecutionError(ValueError):
    """Unzulässige Fahreraktion (z. B. Stopp bereits erledigt)."""


def _min(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 60


def _pt(loc: Location) -> Point:
    return (loc.lat, loc.lng)


# --------------------------------------------------------------------------- Auswertung


def evaluate_tour(tour: Tour, at: datetime, config: TmsConfig) -> TourLive:
    if tour.status in (TourStatus.DRAFT, TourStatus.CANCELLED):
        return evaluate(tour, at, config)  # Planstatus ohne Ausführung
    if tour.execution.mode == "reported":
        live = _evaluate_reported(tour, at, config)
    elif tour.execution.resume is not None:
        live = _evaluate_resumed(tour, at, config)
    else:
        live = evaluate(tour, at, config)
    _complete_forecast(live, config)
    return live


# --------------------------------------------------------------------------- Prognose


def _plan_speed_kmh(tour: Tour) -> float:
    """Planmäßige Durchschnittsgeschwindigkeit der Tour (Strecke / Lenkzeit)."""
    km = sum(s.distance_from_prev_km for s in tour.stops)
    minutes = sum(s.drive_minutes_from_prev for s in tour.stops)
    return km / minutes * 60 if km > 0 and minutes > 0 else 60.0


def _since_break(tour: Tour, at: datetime) -> tuple[float, float]:
    """Lenk- und Arbeitszeit seit Tourstart bzw. letzter Pause (Minuten).

    Letzte Pause: gemeldetes Pausenende der Fahrer-App oder Ende einer zurückliegenden
    Planpause. Arbeitszeit = verstrichene Zeit, Lenkzeit = Arbeitszeit abzüglich der
    Standzeiten an Stopps (Schätzung aus den Rückmeldungen).
    """
    ex = tour.execution
    planned = [
        b.start + timedelta(minutes=b.minutes)
        for b in tour.breaks
        if b.start + timedelta(minutes=b.minutes) <= at
        and tour.stops[min(b.after_sequence, len(tour.stops) - 1)].exec_status in DONE
    ]
    anchor = max(
        (t for t in (ex.started_at, ex.last_break_end, *planned) if t is not None), default=at
    )
    work = max(0.0, _min(anchor, at))
    service = 0.0
    for s in tour.stops:
        if s.actual_arrival is None:
            continue
        a = max(s.actual_arrival, anchor)
        d = min(s.actual_departure or at, at)
        if d > a:
            service += _min(a, d)
    return max(0.0, work - service), work


def _stop_state(stop: TourStop, k: int, arrival: datetime) -> StopState:
    window = stop.window
    return StopState(
        sequence=k,
        kind=stop.kind,
        order_id=stop.order_id,
        name=stop.location.name,
        city=stop.location.city,
        lat=stop.location.lat,
        lng=stop.location.lng,
        planned_arrival=stop.planned_arrival,
        window_start=window.start if window else None,
        window_end=window.end if window else None,
        state="open",
        arrival=arrival,
        departure=None,
        delay_minutes=round(_min(stop.planned_arrival, arrival), 1),
        window_state=(
            window_state(arrival, window.end if window else None, False)
            if stop.kind == "delivery"
            else None
        ),
    )


def _gps_rest(
    tour: Tour,
    first: int,
    at: datetime,
    position: Point,
    pending_break: float,
    config: TmsConfig,
) -> tuple[list[StopState], Forecast]:
    """Restplan ab der GPS-Position neu berechnen (Reihenfolge unverändert).

    Erster Abschnitt: Luftlinie Position -> nächster Stopp x Umwegfaktor bei planmäßiger
    Durchschnittsgeschwindigkeit; weitere Abschnitte wie geplant. Lenkzeitunterbrechungen
    und Ruhepausen werden nach denselben Regeln wie in der Planung eingefügt, ausgehend von
    der geschätzten Lenk- und Arbeitszeit seit der letzten Pause. Planzeiten bleiben die
    verbindliche Bezugsgröße; eine geänderte Reihenfolge bleibt ein Vorschlag (Disponent).
    """
    rest = tour.stops[first:]
    kmh = _plan_speed_kmh(tour)
    start = at + timedelta(minutes=pending_break)
    drive0, work0 = (0.0, 0.0) if pending_break > 0 else _since_break(tour, at)
    nxt, prev = rest[0], tour.stops[first - 1]
    to_next = (
        haversine_km(position[0], position[1], nxt.location.lat, nxt.location.lng)
        * config.detour_factor
    )
    n = len(rest) + 1
    duration = [[0] * n for _ in range(n)]
    duration[0][1] = round(to_next / kmh * 3600)
    for i in range(1, n - 1):
        duration[i][i + 1] = round(rest[i].drive_minutes_from_prev * 60)
    windows = [Window(None, None)]
    for s in rest:
        if s.window is not None and s.kind == "delivery":
            windows.append(
                Window(
                    round((s.window.start - start).total_seconds()),
                    round((s.window.end - start).total_seconds()),
                )
            )
        else:
            windows.append(Window(None, None))
    schedule = simulate(
        list(range(n)),
        duration,
        [0.0, *[s.service_minutes for s in rest]],
        TimeConfig(
            start=start,
            windows=windows,
            drive_limit_s=round(PLAN_DRIVE_LIMIT_MINUTES * 60),
            work_limit_s=round(PLAN_WORK_LIMIT_MINUTES * 60),
            initial_drive_s=round(drive0 * 60),
            initial_work_s=round(work0 * 60),
            max_shift_s=None,
        ),
    )
    states = [
        _stop_state(s, k, timing.arrival)
        for k, (s, timing) in enumerate(zip(rest, schedule.stops[1:], strict=True), start=first)
    ]
    # Mehrstrecke: Umweg über die aktuelle Position ggü. dem geplanten Abschnitt
    via = (
        haversine_km(prev.location.lat, prev.location.lng, position[0], position[1])
        * config.detour_factor
        + to_next
    )
    extra_km = max(0.0, via - nxt.distance_from_prev_km)
    # Pausen: bereits zurückliegende Planpausen, gemeldete bzw. laufende Pause, Prognose
    left = tour.stops[first - 1].actual_departure or tour.execution.started_at or at
    taken = sum(b.minutes for b in tour.breaks if b.after_sequence < first - 1)
    last_break = tour.execution.last_break_end
    if pending_break > 0 or (last_break is not None and last_break > left):
        taken += 45.0
    forecast_breaks = [(b.start, b.duration_s / 60) for b in schedule.breaks]
    # Lenkzeit: geplante Abschnitte bis zum letzten Stopp, seit Abfahrt verstrichene Zeit
    # (ohne Pause) und prognostizierte Restlenkzeit
    since_left = max(0.0, _min(left, at) - (45.0 if pending_break > 0 else 0.0))
    drive_total = (
        sum(s.drive_minutes_from_prev for s in tour.stops[:first])
        + since_left
        + schedule.driving_s / 60
    )
    return states, Forecast(
        source="gps",
        extra_km=round(extra_km, 1),
        extra_drive_minutes=round(max(0.0, drive_total - tour.drive_minutes), 1),
        end_delay_minutes=0.0,
        planned_work_minutes=0.0,
        work_minutes=0.0,
        drive_minutes=0.0,
        shift_minutes=0.0,
        extra_work_minutes=0.0,
        break_minutes=taken + sum(m for _, m in forecast_breaks),
        breaks=forecast_breaks,
        path=[position, *[_pt(s.location) for s in rest]],
    )


def _check(key: str, label: str, value: float, warn: float, limit: float, basis: str) -> DutyCheck:
    state = "violation" if value > limit + 0.5 else "warning" if value > warn + 0.5 else "ok"
    return DutyCheck(key, label, round(value, 1), limit, warn, state, basis)


def _complete_forecast(live: TourLive, config: TmsConfig) -> None:
    """Mehrstrecke, Mehrkosten und Tagesgrenzen aus dem prognostizierten Verlauf.

    Bezug ist die Tour (ein Einsatz je Fahrer und Tag im Dienstplan). Arbeitszeit = Einsatz
    vom Tourstart bis zum prognostizierten Tourende abzüglich Pausen. Personalmehrkosten =
    Mehrarbeitszeit ggü. Plan x Stundensatz; Kraftstoff, Maut und streckenabhängige
    Fahrzeugkosten proportional zur Mehrstrecke (Fixkosten je Einsatztag unverändert).
    Schätzwerte ohne Tachographendaten.
    """
    tour = live.tour
    if live.phase != "in_progress" or live.eta_end is None:
        live.forecast = None
        return
    p = tour.planned_cost
    fc = live.forecast
    planned_breaks = sum(b.minutes for b in tour.breaks)
    if fc is None:
        ratio = live.estimated_cost.fuel_eur / p.fuel_eur if p.fuel_eur > 0 else 1.0
        extra_km = max(0.0, tour.distance_km * (ratio - 1))
        fc = Forecast(
            source="plan",
            extra_km=round(extra_km, 1),
            extra_drive_minutes=round(max(0.0, tour.drive_minutes * (ratio - 1)), 1),
            end_delay_minutes=0.0,
            planned_work_minutes=0.0,
            work_minutes=0.0,
            drive_minutes=0.0,
            shift_minutes=0.0,
            extra_work_minutes=0.0,
            break_minutes=planned_breaks,
        )
    start = tour.execution.started_at or tour.planned_start
    fc.shift_minutes = round(max(0.0, _min(start, live.eta_end)), 1)
    fc.planned_work_minutes = round(_min(tour.planned_start, tour.planned_end) - planned_breaks, 1)
    fc.work_minutes = round(max(0.0, fc.shift_minutes - fc.break_minutes), 1)
    fc.extra_work_minutes = round(max(0.0, fc.work_minutes - fc.planned_work_minutes), 1)
    fc.drive_minutes = round(tour.drive_minutes + fc.extra_drive_minutes, 1)
    fc.end_delay_minutes = round(_min(tour.planned_end, live.eta_end), 1)
    fc.checks = [
        _check(
            "drive",
            "Tageslenkzeit",
            fc.drive_minutes,
            DRIVE_DAY_WARN,
            DRIVE_DAY_LIMIT,
            "Art. 6 Abs. 1 VO (EG) 561/2006: 9 h, höchstens zweimal je Woche 10 h",
        ),
        _check(
            "work",
            "Arbeitszeit",
            fc.work_minutes,
            WORK_DAY_WARN,
            WORK_DAY_LIMIT,
            "§ 3, § 21a ArbZG: werktäglich höchstens 10 h (ohne Pausen)",
        ),
        _check(
            "shift",
            "Einsatzzeit",
            fc.shift_minutes,
            SHIFT_WARN,
            SHIFT_LIMIT,
            "Art. 8 VO (EG) 561/2006: tägliche Ruhezeit 11 h (reduziert 9 h) binnen 24 h",
        ),
    ]
    factor = (tour.distance_km + fc.extra_km) / tour.distance_km if tour.distance_km > 0 else 1.0
    fixed = min(p.vehicle_eur, tour.vehicle_fixed_eur or 0.0)  # Fixkosten je Einsatztag
    fuel, toll = p.fuel_eur * factor, p.toll_eur * factor
    vehicle = fixed + (p.vehicle_eur - fixed) * factor
    labor = p.labor_eur + fc.extra_work_minutes / 60 * config.hourly_wage_eur
    live.estimated_cost = CostBreakdown(
        fuel_eur=round(fuel, 2),
        labor_eur=round(labor, 2),
        toll_eur=round(toll, 2),
        vehicle_eur=round(vehicle, 2),
        total_eur=round(fuel + labor + toll + vehicle, 2),
    )
    e = live.estimated_cost
    fc.extra_cost = CostBreakdown(
        fuel_eur=round(e.fuel_eur - p.fuel_eur, 2),
        labor_eur=round(e.labor_eur - p.labor_eur, 2),
        toll_eur=round(e.toll_eur - p.toll_eur, 2),
        vehicle_eur=round(e.vehicle_eur - p.vehicle_eur, 2),
        total_eur=round(e.total_eur - p.total_eur, 2),
    )
    live.forecast = fc
    flag = {"violation": "duty_overrun", "warning": "duty_risk"}.get(fc.state)
    if flag is not None and flag not in live.events:
        live.events.append(flag)
        live.state = classify(
            live.phase,
            "breakdown" in live.events,
            live.gps_ok,
            live.delay_minutes,
            live.stops,
            config,
            live.events,
        )


def _done_state(stop: TourStop, k: int) -> StopState:
    arrival = stop.actual_arrival
    window = stop.window
    delay = _min(stop.planned_arrival, arrival) if arrival else 0.0
    ws = None
    if stop.kind == "delivery" and stop.exec_status == "done":
        ws = window_state(arrival, window.end if window else None, True)
    state = "done" if stop.exec_status in DONE else "current"
    return StopState(
        sequence=k,
        kind=stop.kind,
        order_id=stop.order_id,
        name=stop.location.name,
        city=stop.location.city,
        lat=stop.location.lat,
        lng=stop.location.lng,
        planned_arrival=stop.planned_arrival,
        window_start=window.start if window else None,
        window_end=window.end if window else None,
        state=state,
        arrival=arrival,
        departure=stop.actual_departure,
        delay_minutes=round(delay, 1),
        window_state=ws,
    )


def _subtour(tour: Tour) -> tuple[Tour, list[TourStop], list[TourStop]]:
    """Restplan als eigenständige Tour ab der Fortsetzungsposition (Simulationsgrundlage)."""
    resume = tour.execution.resume
    assert resume is not None
    prefix = [s for s in tour.stops if s.exec_status in DONE]
    rest = [s for s in tour.stops if s.exec_status not in DONE]
    times = {r.stop_id: r for r in resume.stops}
    start = TourStop(
        id="resume",
        sequence=0,
        kind="resume",
        order_id=None,
        location=Location(name="Fortsetzung", address="", city="", lat=resume.lat, lng=resume.lng),
        planned_arrival=resume.at,
        planned_service_start=resume.at,
        planned_departure=resume.at,
        service_minutes=0,
    )
    stops = [start]
    for k, s in enumerate(rest, start=1):
        t = times.get(s.id)
        if t is None:  # Absicherung: Planzeiten übernehmen
            t = ResumeStop(
                stop_id=s.id,
                arrival=s.planned_arrival,
                service_start=s.planned_service_start,
                departure=s.planned_departure,
                distance_from_prev_km=s.distance_from_prev_km,
                drive_minutes_from_prev=s.drive_minutes_from_prev,
            )
        stops.append(
            s.model_copy(
                update={
                    "sequence": k,
                    "planned_arrival": t.arrival,
                    "planned_service_start": t.service_start,
                    "planned_departure": t.departure,
                    "service_minutes": _min(t.service_start, t.departure),
                    "distance_from_prev_km": t.distance_from_prev_km,
                    "drive_minutes_from_prev": t.drive_minutes_from_prev,
                }
            )
        )
    sub = tour.model_copy(
        update={
            "stops": stops,
            "breaks": resume.breaks,
            "planned_start": resume.at,
            "planned_end": stops[-1].planned_departure,
            "distance_km": sum(s.distance_from_prev_km for s in stops),
            "scenario": resume.scenario,
            "status": TourStatus.IN_PROGRESS,
        }
    )
    return sub, prefix, rest


def _current_delay(stops: list[StopState]) -> float:
    nxt = next((s for s in stops if s.state in ("current", "open", "blocked")), None)
    if nxt is not None:
        return max(0.0, nxt.delay_minutes)
    return max(0.0, stops[-1].delay_minutes) if stops else 0.0


def _evaluate_resumed(tour: Tour, at: datetime, config: TmsConfig) -> TourLive:
    resume = tour.execution.resume
    assert resume is not None
    sub, prefix, rest = _subtour(tour)
    live = evaluate(sub, at, config)
    states = [_done_state(s, k) for k, s in enumerate(prefix)]
    for k, (orig, st) in enumerate(zip(rest, live.stops[1:], strict=True), start=len(prefix)):
        delay = _min(orig.planned_arrival, st.arrival) if st.arrival else st.delay_minutes
        st.sequence = k
        st.planned_arrival = orig.planned_arrival
        st.delay_minutes = round(delay, 1)
        states.append(st)
    broken = "breakdown" in live.events
    phase = live.phase if live.phase != "planned" else "in_progress"
    delay = _current_delay(states)
    if phase == "completed":
        delay = max(0.0, states[-1].delay_minutes)
    driven_minutes = resume.driven_minutes + live.driven_minutes
    since_break = live.since_break_minutes + (
        resume.drive_since_break_minutes
        if live.since_break_minutes >= live.driven_minutes - 1e-6
        else 0.0
    )
    total = max(1e-6, _min(tour.planned_start, max(tour.planned_end, sub.planned_end)))
    progress = min(1.0, max(0.0, _min(tour.planned_start, min(at, sub.planned_end)) / total))
    if phase == "completed":
        progress = 1.0
    traveled = [(p.lat, p.lng) for p in resume.traveled] or [_pt(tour.stops[0].location)]
    traveled = [*traveled, *live.traveled_path[1:]]
    planned_path = [_pt(s.location) for s in prefix] + live.planned_path
    km_factor = 1.0 + (0.03 if "route_deviation" in live.events else 0.0)
    return TourLive(
        tour=tour,
        at=at,
        phase=phase,
        state=classify(phase, broken, live.gps_ok, delay, states, config, live.events),
        progress=round(progress, 4),
        position=live.position,
        last_update=live.last_update,
        gps_ok=live.gps_ok,
        delay_minutes=round(delay, 1),
        eta_end=live.eta_end,
        next_stop=next((s.sequence for s in states if s.state in ("open", "current")), None),
        stops=states,
        driven_km=round(resume.driven_km + live.driven_km, 1),
        driven_minutes=round(driven_minutes, 1),
        remaining_drive_day_minutes=round(max(0.0, DAILY_DRIVE_LIMIT_MIN - driven_minutes), 1),
        remaining_drive_block_minutes=round(max(0.0, DRIVE_BLOCK_LIMIT_MIN - since_break), 1),
        activity=live.activity,
        driver_status=live.driver_status,
        estimated_cost=estimate_cost(tour, delay, km_factor, config.hourly_wage_eur),
        planned_path=planned_path,
        traveled_path=traveled,
        events=live.events,
        position_source="simulated",
        since_break_minutes=round(since_break, 1),
        resume_at=live.resume_at,
    )


def _evaluate_reported(tour: Tour, at: datetime, config: TmsConfig) -> TourLive:
    """Ist-basierte Auswertung (Fahrer-App/Telematik) mit Prognose der offenen Stopps."""
    ex = tour.execution
    stops = tour.stops
    events: list[str] = []
    started = ex.started_at is not None
    pings = [p for p in ex.pings if p.at <= at]
    last_ping = pings[-1] if pings else None

    if not started:
        phase = "planned"
    elif ex.aborted_at is not None or tour.status == TourStatus.ABORTED:
        phase = "aborted"
    elif ex.completed_at is not None or tour.status == TourStatus.COMPLETED:
        phase = "completed"
    else:
        phase = "in_progress"
    if phase == "aborted" and ex.abort_reason == "breakdown":
        events.append("breakdown")

    states: list[StopState] = []
    # Zeitlicher Cursor für die Prognose
    if not started:
        late_start = max(0.0, _min(tour.planned_start, at))
        cursor = tour.planned_start + timedelta(minutes=late_start)
        if late_start > NOT_STARTED_GRACE_MIN and tour.status in (
            TourStatus.RELEASED,
            TourStatus.ASSIGNED,
        ):
            events.append("not_started")
    else:
        cursor = ex.started_at
    previous: TourStop | None = None
    blocked = phase == "aborted"
    pending_break = 0.0
    if ex.activity == "break" and ex.activity_since is not None:
        pending_break = max(0.0, 45 - _min(ex.activity_since, at))
    first_open = True
    first_open_k: int | None = None
    first_cursor: datetime | None = None
    for k, stop in enumerate(stops):
        window = stop.window
        if stop.exec_status in DONE:
            states.append(_done_state(stop, k))
            cursor = stop.actual_departure or stop.actual_arrival or cursor
            previous = stop
            continue
        if stop.exec_status == "arrived":
            st = _done_state(stop, k)
            st.state = "current"
            departure = max(
                at, (stop.actual_arrival or at) + timedelta(minutes=stop.service_minutes)
            )
            if stop.kind == "delivery":
                st.window_state = window_state(st.arrival, window.end if window else None, True)
            states.append(st)
            cursor = departure
            previous = stop
            first_open = False
            continue
        if blocked:
            states.append(
                StopState(
                    sequence=k,
                    kind=stop.kind,
                    order_id=stop.order_id,
                    name=stop.location.name,
                    city=stop.location.city,
                    lat=stop.location.lat,
                    lng=stop.location.lng,
                    planned_arrival=stop.planned_arrival,
                    window_start=window.start if window else None,
                    window_end=window.end if window else None,
                    state="blocked",
                    arrival=None,
                    departure=None,
                    delay_minutes=0.0,
                    window_state="late" if stop.kind == "delivery" else None,
                )
            )
            continue
        # offener Stopp: Ankunftsprognose
        if first_open:
            first_open_k, first_cursor = k, cursor
        drive = stop.drive_minutes_from_prev
        if not started and k == 0:
            arrival = cursor
        elif first_open and started and previous is not None:
            share = 1.0
            if last_ping is not None and last_ping.at >= cursor:
                leg = max(0.1, stop.distance_from_prev_km)
                rest_km = (
                    haversine_km(last_ping.lat, last_ping.lng, stop.location.lat, stop.location.lng)
                    * config.detour_factor
                )
                share = min(1.0, rest_km / leg)
                arrival = max(at, last_ping.at) + timedelta(minutes=drive * share)
            else:
                arrival = max(at, cursor + timedelta(minutes=drive))
            arrival += timedelta(minutes=pending_break)
        else:
            arrival = cursor + timedelta(minutes=drive)
        for b in tour.breaks:
            if previous is not None and b.after_sequence == previous.sequence and started:
                if first_open and pending_break > 0:
                    continue
                arrival += timedelta(minutes=b.minutes)
        service_start = arrival
        if window is not None and stop.kind == "delivery" and arrival < window.start:
            service_start = window.start
        departure = service_start + timedelta(minutes=stop.service_minutes)
        delay = _min(stop.planned_arrival, arrival)
        states.append(
            StopState(
                sequence=k,
                kind=stop.kind,
                order_id=stop.order_id,
                name=stop.location.name,
                city=stop.location.city,
                lat=stop.location.lat,
                lng=stop.location.lng,
                planned_arrival=stop.planned_arrival,
                window_start=window.start if window else None,
                window_end=window.end if window else None,
                state="open",
                arrival=arrival,
                departure=None,
                delay_minutes=round(delay, 1),
                window_state=(
                    window_state(arrival, window.end if window else None, False)
                    if stop.kind == "delivery"
                    else None
                ),
            )
        )
        cursor = departure
        previous = stop
        first_open = False

    # Neuberechnung ab GPS-Position: Fahrzeug unterwegs zum nächsten offenen Stopp. Steht
    # ein Stopp noch auf „angekommen“, die GPS-Position liegt aber deutlich davon entfernt,
    # ist das Fahrzeug offenbar ohne Abfahrtsmeldung weitergefahren.
    gps_forecast: Forecast | None = None
    arrived_k = next((k for k, s in enumerate(stops) if s.exec_status == "arrived"), None)
    left_unconfirmed = False
    if arrived_k is not None and last_ping is not None and phase == "in_progress":
        here = stops[arrived_k]
        left_unconfirmed = (
            here.actual_arrival is None or last_ping.at >= here.actual_arrival
        ) and haversine_km(
            last_ping.lat, last_ping.lng, here.location.lat, here.location.lng
        ) > STOP_RADIUS_KM
    next_open_k = next((k for k, s in enumerate(stops) if s.exec_status == "open"), None)
    reroute_from: int | None = None
    if phase == "in_progress" and last_ping is not None:
        if (
            arrived_k is None
            and first_open_k is not None
            and first_open_k > 0
            and first_cursor is not None
            and last_ping.at >= first_cursor
        ):
            reroute_from = first_open_k
        elif left_unconfirmed and arrived_k is not None and next_open_k == arrived_k + 1:
            reroute_from = next_open_k
    if reroute_from is not None and last_ping is not None:
        rest_states, gps_forecast = _gps_rest(
            tour, reroute_from, at, (last_ping.lat, last_ping.lng), pending_break, config
        )
        states[reroute_from:] = rest_states
        if left_unconfirmed and arrived_k is not None:
            events.append("departure_unconfirmed")

    # Position
    done_stops = [s for s in stops if s.exec_status in DONE or s.exec_status == "arrived"]
    current = next((s for s in stops if s.exec_status == "arrived"), None)
    if left_unconfirmed:
        current = None  # GPS zeigt: Fahrzeug hat den Stopp verlassen
    next_open = next((s for s in stops if s.exec_status not in (*DONE, "arrived")), None)
    position_source = "estimated"
    if last_ping is not None:
        position: Point = (last_ping.lat, last_ping.lng)
        position_source = "gps"
    elif current is not None:
        position = _pt(current.location)
    elif not started or not done_stops:
        position = _pt(stops[0].location)
    elif next_open is not None and phase == "in_progress":
        last = done_stops[-1]
        dep = last.actual_departure or last.actual_arrival or at
        span = max(1.0, next_open.drive_minutes_from_prev)
        position = lerp(_pt(last.location), _pt(next_open.location), min(1.0, _min(dep, at) / span))
    else:
        position = _pt(done_stops[-1].location)

    gps_ok = True
    last_update = last_ping.at if last_ping else None
    event_times = [t for s in stops for t in (s.actual_arrival, s.actual_departure) if t]
    if ex.started_at:
        event_times.append(ex.started_at)
    if last_update is None and event_times:
        last_update = (
            max(t for t in event_times if t <= at) if any(t <= at for t in event_times) else None
        )
    if last_ping is not None and phase == "in_progress":
        if _min(last_ping.at, at) > config.gps_stale_minutes:
            gps_ok = False
            events.append("gps_lost")
        # Stillstand außerhalb eines Stopps
        if current is None:
            recent = [p for p in pings if _min(p.at, at) <= STANDSTILL_MINUTES + 5]
            if len(recent) >= 2 and _min(recent[0].at, recent[-1].at) >= STANDSTILL_MINUTES:
                spread = max(
                    haversine_km(recent[0].lat, recent[0].lng, p.lat, p.lng) for p in recent
                )
                near_stop = min(
                    haversine_km(last_ping.lat, last_ping.lng, s.location.lat, s.location.lng)
                    for s in stops
                )
                if spread < STANDSTILL_RADIUS_KM and near_stop > 1.0:
                    events.append("unplanned_stop")

    # Routenabweichung: Abstand der GPS-Position von der Planstrecke (alle Abschnitte)
    off_route: float | None = None
    if last_ping is not None and phase == "in_progress":
        off_route, level = route_offset(position, [_pt(s.location) for s in stops], config)
        if level == "critical":
            events.extend(["route_deviation", "off_route"])
        elif level == "warning":
            events.append("route_deviation")

    # Tätigkeit
    if phase == "completed":
        activity = "done"
    elif phase == "planned":
        activity = "waiting"
    elif ex.activity == "break" and pending_break > 0:
        activity = "break"
    elif current is not None:
        activity = "loading" if current.kind == "depot_start" else "unloading"
    elif phase == "aborted" or "unplanned_stop" in events:
        activity = "stopped"
    else:
        activity = "driving"
    driver_status = DRIVER_STATUS_BY_ACTIVITY[activity]
    if not gps_ok:
        from .domain import DriverStatus

        driver_status = DriverStatus.OFFLINE

    # Fahrleistung (Schätzung)
    driven_km = sum(s.distance_from_prev_km for s in done_stops)
    driven_minutes = sum(s.drive_minutes_from_prev for s in done_stops)
    if phase == "in_progress" and current is None and next_open is not None and done_stops:
        last = done_stops[-1]
        dep = last.actual_departure or last.actual_arrival or at
        elapsed = min(next_open.drive_minutes_from_prev, max(0.0, _min(dep, at)))
        driven_minutes += elapsed
        if next_open.drive_minutes_from_prev:
            driven_km += next_open.distance_from_prev_km * (
                elapsed / next_open.drive_minutes_from_prev
            )
    since_break = driven_minutes
    if ex.last_break_end is not None:
        since_break = min(driven_minutes, max(0.0, _min(ex.last_break_end, at)) * 0.8)
    if since_break > DRIVE_BLOCK_LIMIT_MIN:
        since_break = since_break % DRIVE_BLOCK_LIMIT_MIN  # Pause wurde offenbar eingelegt

    eta_end = states[-1].departure or states[-1].arrival if states else None
    if phase == "completed":
        eta_end = ex.completed_at or (stops[-1].actual_arrival if stops else None)
    if phase == "aborted":
        eta_end = None
    delay = _current_delay(states)
    if phase == "planned":
        delay = max(0.0, _min(tour.planned_start, at)) if at > tour.planned_start else 0.0
    if phase == "completed":
        delay = max(0.0, states[-1].delay_minutes) if states else 0.0
    start_ref = ex.started_at or tour.planned_start
    if phase == "completed":
        progress = 1.0
    elif phase == "planned" or eta_end is None:
        deliveries = [s for s in states if s.kind == "delivery"]
        progress = (
            sum(1 for s in deliveries if s.state == "done") / len(deliveries)
            if deliveries and started
            else 0.0
        )
    else:
        progress = max(0.0, min(0.99, _min(start_ref, at) / max(1.0, _min(start_ref, eta_end))))

    if pings:
        traveled: list[Point] = [_pt(stops[0].location), *[(p.lat, p.lng) for p in pings]]
    else:
        traveled = [_pt(s.location) for s in done_stops] or [_pt(stops[0].location)]
        if phase == "in_progress" and current is None:
            traveled.append(position)
    broken = "breakdown" in events
    return TourLive(
        tour=tour,
        at=at,
        phase=phase,
        state=classify(phase, broken, gps_ok, delay, states, config, events),
        progress=round(progress, 4),
        position=position,
        last_update=last_update,
        gps_ok=gps_ok,
        delay_minutes=round(delay, 1),
        eta_end=eta_end,
        next_stop=next((s.sequence for s in states if s.state in ("open", "current")), None),
        stops=states,
        driven_km=round(driven_km, 1),
        driven_minutes=round(driven_minutes, 1),
        remaining_drive_day_minutes=round(max(0.0, DAILY_DRIVE_LIMIT_MIN - driven_minutes), 1),
        remaining_drive_block_minutes=round(max(0.0, DRIVE_BLOCK_LIMIT_MIN - since_break), 1),
        activity=activity,
        driver_status=driver_status,
        estimated_cost=estimate_cost(tour, delay, 1.0, config.hourly_wage_eur),
        planned_path=[_pt(s.location) for s in stops],
        traveled_path=traveled,
        events=events,
        position_source=position_source,
        since_break_minutes=round(since_break, 1),
        off_route_km=off_route,
        forecast=gps_forecast,
    )


def route_offset(p: Point, path: list[Point], config: TmsConfig) -> tuple[float, str | None]:
    """Kleinster Abstand von ``p`` zur Planstrecke und Stufe (``warning``/``critical``).

    Die Planstrecke ist schematisch (Luftlinie zwischen den Stopps). Je Abschnitt gilt als
    Toleranz der größere Wert aus fester Schwelle und 20 % (Warnung) bzw. 40 % (kritisch)
    der Abschnittslänge, damit der übliche Straßenverlauf nicht als Abweichung zählt.
    """
    if len(path) < 2:
        return 0.0, None
    best = float("inf")
    level: str | None = "critical"
    for a, b in zip(path, path[1:], strict=False):
        d = _off_route_km(p, a, b)
        length = haversine_km(a[0], a[1], b[0], b[1])
        best = min(best, d)
        if d <= max(config.off_route_warning_km, 0.2 * length):
            level = None
        elif level == "critical" and d <= max(config.off_route_critical_km, 0.4 * length):
            level = "warning"
    return round(best, 1), level


def _off_route_km(p: Point, a: Point, b: Point) -> float:
    """Näherungsweiser Abstand eines Punkts von der Strecke a-b (flache Projektion)."""
    ax, ay = a[1], a[0]
    bx, by = b[1], b[0]
    px, py = p[1], p[0]
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return haversine_km(p[0], p[1], a[0], a[1])
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return haversine_km(p[0], p[1], ay + t * dy, ax + t * dx)


# --------------------------------------------------------------------------- Einfrieren


def freeze(tour: Tour, at: datetime, config: TmsConfig) -> tuple[TourLive, float]:
    """Simulierten Verlauf bis ``at`` als Ist-Zeiten übernehmen (verändert ``tour``).

    Rückgabe: Auswertung zum Zeitpunkt ``at`` und Restbedienzeit des gerade bedienten
    Stopps (Minuten, 0 wenn das Fahrzeug unterwegs ist).
    """
    live = evaluate_tour(tour, at, config)
    if tour.execution.mode == "reported" or live.phase == "planned":
        return live, 0.0
    remaining_service = 0.0
    by_seq = {s.sequence: s for s in live.stops}
    for k, stop in enumerate(tour.stops):
        st = by_seq.get(k)
        if st is None or stop.exec_status in DONE:
            continue
        if st.state == "done":
            stop.actual_arrival = st.arrival
            stop.actual_departure = st.departure
            stop.exec_status = "done"
        elif st.state == "current":
            stop.actual_arrival = st.arrival
            stop.exec_status = "arrived"
            served = max(0.0, _min(st.arrival, at)) if st.arrival else 0.0
            remaining_service = max(0.0, stop.service_minutes - served)
    if tour.execution.started_at is None:
        tour.execution.started_at = tour.stops[0].actual_arrival or tour.planned_start
    tour.execution.resume = SimResume(
        at=at,
        lat=live.position[0],
        lng=live.position[1],
        drive_since_break_minutes=live.since_break_minutes,
        driven_minutes=live.driven_minutes,
        driven_km=live.driven_km,
        scenario=Scenario(),
        traveled=[LatLng(lat=p[0], lng=p[1]) for p in live.traveled_path],
    )
    if live.phase == "aborted":
        tour.execution.aborted_at = tour.execution.aborted_at or at
        tour.execution.abort_reason = tour.execution.abort_reason or "breakdown"
    return live, remaining_service


def rest_points(
    tour: Tour, at: datetime, position: Point, remaining_service: float
) -> tuple[list[PlanStop], list[TourStop]]:
    """Planpunkte ab der aktuellen Position: [Position] + offene Stopps (inkl. Depotende)."""
    rest = [s for s in tour.stops if s.exec_status not in DONE]
    points = [
        PlanStop(
            Location(
                name="Aktuelle Position", address="", city="", lat=position[0], lng=position[1]
            ),
            0.0,
            "resume",
        )
    ]
    for s in rest:
        service = remaining_service if s.exec_status == "arrived" else s.service_minutes
        points.append(PlanStop(s.location, service, s.kind, s.order_id, s.window))
    return points, rest


def set_resume_plan(
    tour: Tour, vehicle: VehicleType, at: datetime, config: TmsConfig, remaining_service: float
) -> None:
    """Restplan (feste Reihenfolge) ab Fortsetzungszeitpunkt berechnen (nur Simulation)."""
    resume = tour.execution.resume
    if resume is None:
        return
    points, rest = rest_points(tour, at, (resume.lat, resume.lng), remaining_service)
    plan = plan_tour(points, vehicle, at, config, keep_order=True, max_shift_minutes=None)
    resume.stops = [
        ResumeStop(
            stop_id=s.id,
            arrival=ps.planned_arrival,
            service_start=ps.planned_service_start,
            departure=ps.planned_departure,
            distance_from_prev_km=ps.distance_from_prev_km,
            drive_minutes_from_prev=ps.drive_minutes_from_prev,
        )
        for s, ps in zip(rest, plan.stops[1:], strict=True)
    ]
    resume.breaks = plan.breaks


# --------------------------------------------------------------------------- Fahreraktionen


def take_over(tour: Tour, at: datetime, config: TmsConfig) -> None:
    """Simulierte Tour auf Rückmeldungen umstellen (erste Fahrer-App-Aktion in der Demo)."""
    if tour.execution.mode == "reported":
        return
    live, _ = freeze(tour, at, config)
    if live.phase != "planned":
        tour.execution.started_at = tour.execution.started_at or tour.planned_start
        # Gespeicherten Status an den simulierten Verlauf angleichen, damit Rückmeldungen
        # an einer bereits laufenden (bzw. beendeten) Tour konsistent geprüft werden
        if live.phase == "in_progress" and tour.status in RELEASED_STATUSES:
            tour.status = TourStatus.IN_PROGRESS
        elif live.phase == "completed" and tour.status in ACTIVE_TOUR_STATUSES:
            tour.status = TourStatus.COMPLETED
            done = [s.actual_departure or s.actual_arrival for s in tour.stops]
            tour.execution.completed_at = max((d for d in done if d), default=at)
        elif live.phase == "aborted" and tour.status in ACTIVE_TOUR_STATUSES:
            tour.status = TourStatus.ABORTED
    tour.execution.mode = "reported"
    tour.execution.resume = None


def _stop(tour: Tour, stop_id: str) -> TourStop:
    stop = next((s for s in tour.stops if s.id == stop_id), None)
    if stop is None:
        raise ExecutionError("Stopp nicht gefunden")
    return stop


def _bump(tour: Tour, at: datetime, status: str, note: str | None = None) -> None:
    tour.rev += 1
    tour.history.append(StatusChange(at=at, status=status, note=note))


def start_tour(tour: Tour, at: datetime) -> None:
    if tour.status not in (TourStatus.RELEASED, TourStatus.ASSIGNED):
        raise ExecutionError("Nur freigegebene Touren können gestartet werden")
    if tour.execution.started_at is not None:
        raise ExecutionError("Tour ist bereits gestartet")
    tour.execution.started_at = at
    first = tour.stops[0]
    first.actual_arrival = at
    first.exec_status = "arrived"
    tour.status = TourStatus.IN_PROGRESS
    _bump(tour, at, TourStatus.IN_PROGRESS, "Tour gestartet (Fahrer-App)")


def arrive(tour: Tour, stop_id: str, at: datetime) -> TourStop:
    _require_running(tour)
    stop = _stop(tour, stop_id)
    if stop.exec_status != "open":
        raise ExecutionError("Stopp ist bereits angefahren oder erledigt")
    busy = next((s for s in tour.stops if s.exec_status == "arrived"), None)
    if busy is not None:
        raise ExecutionError(f"Stopp „{busy.location.name}“ ist noch nicht abgeschlossen")
    stop.actual_arrival = at
    stop.exec_status = "arrived"
    _bump(tour, at, "arrived", stop.location.name)
    return stop


def complete(
    tour: Tour, stop_id: str, at: datetime, pod_name: str | None, note: str | None
) -> TourStop:
    _require_running(tour)
    stop = _stop(tour, stop_id)
    if stop.exec_status in DONE:
        raise ExecutionError("Stopp ist bereits abgeschlossen")
    if stop.exec_status == "open":
        busy = next((s for s in tour.stops if s.exec_status == "arrived"), None)
        if busy is not None and busy.id != stop.id:
            raise ExecutionError(f"Stopp „{busy.location.name}“ ist noch nicht abgeschlossen")
        stop.actual_arrival = at
    stop.actual_departure = at
    stop.exec_status = "done"
    stop.pod_name = pod_name
    stop.exec_note = note
    if stop.kind == "depot_end" or all(s.exec_status in DONE for s in tour.stops):
        tour.execution.completed_at = at
        tour.status = TourStatus.COMPLETED
        _bump(tour, at, TourStatus.COMPLETED, "Tour abgeschlossen")
    else:
        _bump(tour, at, "stop_done", stop.location.name)
    return stop


def fail(tour: Tour, stop_id: str, at: datetime, reason: str) -> TourStop:
    _require_running(tour)
    stop = _stop(tour, stop_id)
    if stop.kind != "delivery":
        raise ExecutionError("Nur Zustellungen können als gescheitert gemeldet werden")
    if stop.exec_status in DONE:
        raise ExecutionError("Stopp ist bereits abgeschlossen")
    stop.actual_arrival = stop.actual_arrival or at
    stop.actual_departure = at
    stop.exec_status = "failed"
    stop.exec_note = reason
    _bump(tour, at, "stop_failed", f"{stop.location.name}: {reason}")
    return stop


def add_ping(tour: Tour, at: datetime, lat: float, lng: float, source: str) -> bool:
    """Positionsmeldung speichern; Rückgabe: ob persistiert werden sollte (gedrosselt)."""
    pings = tour.execution.pings
    persist = not pings or _min(pings[-1].at, at) >= 1.0
    ping = PositionPing(at=at, lat=lat, lng=lng, source=source)
    if pings and at < pings[-1].at:
        # nachgesendete Meldung (Offline-Puffer): zeitlich einsortieren
        pings.insert(bisect_right([p.at for p in pings], at), ping)
    else:
        pings.append(ping)
    if len(pings) > MAX_PINGS:
        del pings[: len(pings) - MAX_PINGS]
    return persist


def set_activity(tour: Tour, at: datetime, activity: str) -> None:
    ex = tour.execution
    if ex.activity == "break" and activity != "break":
        ex.last_break_end = at
    ex.activity = activity
    ex.activity_since = at
    tour.rev += 1


def abort(tour: Tour, at: datetime, reason: str) -> None:
    tour.execution.aborted_at = at
    tour.execution.abort_reason = reason
    tour.status = TourStatus.ABORTED
    _bump(tour, at, TourStatus.ABORTED, reason)


def resume_after_abort(tour: Tour, at: datetime) -> None:
    if tour.execution.aborted_at is None:
        raise ExecutionError("Tour ist nicht unterbrochen")
    tour.execution.aborted_at = None
    tour.execution.abort_reason = None
    tour.status = TourStatus.IN_PROGRESS
    _bump(tour, at, TourStatus.IN_PROGRESS, "Tour fortgesetzt")


def _require_running(tour: Tour) -> None:
    if tour.status == TourStatus.ABORTED:
        raise ExecutionError("Tour ist unterbrochen")
    if tour.execution.started_at is None or tour.status != TourStatus.IN_PROGRESS:
        raise ExecutionError("Tour ist nicht gestartet")


def sync_order_status(order: Order, stop: TourStop, at: datetime, tour_number: str) -> None:
    """Gespeicherten Auftragsstatus nach einer Rückmeldung fortschreiben."""
    if stop.exec_status == "done" and order.status != OrderStatus.DELIVERED:
        order.status = OrderStatus.DELIVERED
        note = f"Tour {tour_number}" + (f", Empfänger: {stop.pod_name}" if stop.pod_name else "")
        order.history.append(StatusChange(at=at, status=OrderStatus.DELIVERED, note=note))
    elif stop.exec_status == "failed":
        order.status = OrderStatus.OPEN
        order.tour_id = None
        order.driver_id = None
        order.history.append(
            StatusChange(
                at=at,
                status=OrderStatus.OPEN,
                note=f"Zustellung gescheitert ({stop.exec_note}), neu disponieren",
            )
        )
