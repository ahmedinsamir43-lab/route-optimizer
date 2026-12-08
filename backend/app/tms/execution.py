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

from .config import TmsConfig
from .domain import (
    ACTIVE_TOUR_STATUSES,
    RELEASED_STATUSES,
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
    Point,
    StopState,
    TourLive,
    classify,
    estimate_cost,
    evaluate,
    window_state,
)
from .planning import PlanStop, plan_tour

DONE = ("done", "failed", "transferred")
MAX_PINGS = 300
STANDSTILL_MINUTES = 20.0
STANDSTILL_RADIUS_KM = 0.3
NOT_STARTED_GRACE_MIN = 15.0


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
        return _evaluate_reported(tour, at, config)
    if tour.execution.resume is not None:
        return _evaluate_resumed(tour, at, config)
    return evaluate(tour, at, config)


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

    # Position
    done_stops = [s for s in stops if s.exec_status in DONE or s.exec_status == "arrived"]
    current = next((s for s in stops if s.exec_status == "arrived"), None)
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
