"""Ist-Zustand einer Tour zu einem Zeitpunkt t (Position, Fortschritt, ETA, Verspätung).

Bezugsgröße ist der Planzeitplan der Tour (aus ``app.timeplan.simulate``). Der simulierte
Verlauf (``Tour.scenario``) bildet Abweichungen ab:

- Verspätung: Die Planzeit wird gleichmäßig gestreckt, r = Endverspätung / Plandauer.
  Ein Planzeitpunkt tau wird zur Realzeit tau * (1 + r) erreicht.
- Ungeplanter Halt: Zum Planzeitpunkt tau_s steht das Fahrzeug zusätzlich d_s Minuten.
- GPS-Ausfall: Ab dem Ereigniszeitpunkt bleibt die letzte bekannte Position stehen.
- Routenabweichung: Der laufende Abschnitt führt über einen seitlich versetzten Punkt.
- Fahrzeugausfall: Das Fahrzeug bleibt ab tau_b stehen; offene Stopps sind gefährdet.

ETA-Fortschreibung (bewusst einfach, Phase 1): ETA_k = Plan-Ankunft_k + aktuelle
Verspätung. Lenkzeiten sind Schätzwerte aus Plan und Verlauf, keine Tachographendaten.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import TmsConfig
from .domain import (
    CostBreakdown,
    DriverStatus,
    LiveState,
    OrderStatus,
    Tour,
    TourStatus,
)
from .geo import haversine_km, lerp, offset_midpoint

DAILY_DRIVE_LIMIT_MIN = 540.0  # Art. 6 Abs. 1 VO (EG) Nr. 561/2006
DRIVE_BLOCK_LIMIT_MIN = 270.0  # Art. 7 VO (EG) Nr. 561/2006
DEVIATION_KM = 6.0
# Panne: Standzeit bis zur Weiterfahrt (Pannenhilfe vor Ort), sofern das Szenario keine nennt.
# Annahme für den Demonstrator; Touren werden nicht abgebrochen.
BREAKDOWN_REPAIR_MINUTES = 75.0

Point = tuple[float, float]


@dataclass
class Segment:
    kind: str  # "drive" | "break" | "service"
    t0: float  # Planminuten ab Tourstart
    t1: float
    seq: int  # Ziel-Stopp (drive/break) bzw. Stopp (service)
    share0: float = 0.0  # Anteil der Abschnittsstrecke zu Beginn (nur drive)
    share1: float = 0.0


@dataclass
class StopState:
    sequence: int
    kind: str
    order_id: str | None
    name: str
    city: str
    lat: float
    lng: float
    planned_arrival: datetime
    window_start: datetime | None
    window_end: datetime | None
    state: str  # "done" | "current" | "open" | "blocked"
    arrival: datetime | None  # Ist (done/current) bzw. ETA (open)
    departure: datetime | None
    delay_minutes: float
    window_state: str | None  # "ok" | "risk" | "late" | None


@dataclass
class DutyCheck:
    """Prognose einer Tages-Grenze (Lenkzeit, Arbeitszeit, Einsatzzeit) für die Tour."""

    key: str  # drive | work | shift
    label: str
    minutes: float  # prognostizierter Wert
    limit: float  # gesetzliche Grenze (Verstoß darüber)
    warn: float  # Hinweis ab diesem Wert
    state: str  # ok | warning | violation
    basis: str  # Rechtsgrundlage bzw. Erläuterung


@dataclass
class Forecast:
    """Auswirkungen des aktuellen Verlaufs auf Restplan, Kosten und Tagesgrenzen."""

    source: str  # gps: Restplan ab GPS-Position neu berechnet | plan: Fortschreibung
    extra_km: float  # Mehrstrecke ggü. Plan (Schätzung)
    extra_drive_minutes: float
    end_delay_minutes: float  # prognostiziertes Tourende - geplantes Tourende
    planned_work_minutes: float
    work_minutes: float
    drive_minutes: float
    shift_minutes: float
    extra_work_minutes: float
    break_minutes: float = 0.0  # Pausen insgesamt (zurückliegend und prognostiziert)
    checks: list[DutyCheck] = field(default_factory=list)
    breaks: list[tuple[datetime, float]] = field(default_factory=list)  # prognostiziert
    path: list[Point] = field(default_factory=list)  # Restroute ab Position (Luftlinie)
    extra_cost: CostBreakdown | None = None

    @property
    def state(self) -> str:
        states = {c.state for c in self.checks}
        return "violation" if "violation" in states else "warning" if "warning" in states else "ok"


@dataclass
class TourLive:
    tour: Tour
    at: datetime
    phase: str  # planned | in_progress | completed | aborted
    state: LiveState
    progress: float
    position: Point
    last_update: datetime | None
    gps_ok: bool
    delay_minutes: float
    eta_end: datetime | None
    next_stop: int | None
    stops: list[StopState]
    driven_km: float
    driven_minutes: float
    remaining_drive_day_minutes: float
    remaining_drive_block_minutes: float
    activity: str  # waiting | loading | driving | break | unloading | stopped | done
    driver_status: DriverStatus
    estimated_cost: CostBreakdown
    planned_path: list[Point]
    traveled_path: list[Point]
    events: list[str] = field(default_factory=list)
    position_source: str = "simulated"  # simulated | gps | estimated
    off_route_km: float | None = None  # Abstand der GPS-Position von der Planstrecke
    since_break_minutes: float = 0.0
    resume_at: datetime | None = None  # Weiterfahrt nach Panne (Stillstand)
    forecast: Forecast | None = None

    @property
    def window_violations(self) -> int:
        return sum(1 for s in self.stops if s.window_state == "late")

    @property
    def window_risks(self) -> int:
        return sum(1 for s in self.stops if s.window_state == "risk")

    @property
    def window_status(self) -> str:
        if self.window_violations:
            return "late"
        if self.window_risks:
            return "risk"
        return "ok"


def _minutes(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 60


def timeline(tour: Tour) -> list[Segment]:
    """Planablauf als Folge von Fahr-, Pausen- und Standzeitsegmenten."""
    start = tour.planned_start
    segments: list[Segment] = []
    stops = tour.stops
    for k, stop in enumerate(stops):
        if k > 0:
            prev = stops[k - 1]
            t0 = _minutes(start, prev.planned_departure)
            t1 = _minutes(start, stop.planned_arrival)
            pauses = sorted(
                (_minutes(start, b.start), b.minutes)
                for b in tour.breaks
                if b.after_sequence == k - 1
            )
            drive_total = max(1e-6, (t1 - t0) - sum(m for _, m in pauses))
            cursor, driven = t0, 0.0
            for b_start, b_min in pauses:
                if b_start > cursor:
                    d = b_start - cursor
                    segments.append(
                        Segment(
                            "drive",
                            cursor,
                            b_start,
                            k,
                            driven / drive_total,
                            (driven + d) / drive_total,
                        )
                    )
                    driven += d
                segments.append(Segment("break", b_start, b_start + b_min, k, 0, 0))
                cursor = b_start + b_min
            if t1 > cursor:
                segments.append(Segment("drive", cursor, t1, k, driven / drive_total, 1.0))
        segments.append(
            Segment(
                "service",
                _minutes(start, stop.planned_arrival),
                _minutes(start, stop.planned_departure),
                k,
            )
        )
    return segments


class _Clock:
    """Abbildung Planzeit (tau) <-> Realzeit (e), beides in Minuten ab Planstart."""

    def __init__(self, tour: Tour) -> None:
        s = tour.scenario
        self.duration = max(1e-6, _minutes(tour.planned_start, tour.planned_end))
        self.r = max(0.0, s.final_delay_minutes) / self.duration
        # ungeplanter Halt und Panne: Stillstand, danach Weiterfahrt mit Verspätung
        halt = s.kind in ("unplanned_stop", "breakdown")
        self.breakdown = s.kind == "breakdown"
        self.stop_tau = s.event_at_share * self.duration if halt else None
        if self.stop_tau is not None:
            # Halt bzw. Panne nicht mitten in der Fahrtunterbrechung: Die Pause bliebe sonst
            # zerteilt und zählte nicht mehr (Art. 7 VO (EG) Nr. 561/2006)
            for seg in timeline(tour):
                if seg.kind == "break" and seg.t0 <= self.stop_tau < seg.t1:
                    self.stop_tau = seg.t1
        self.stop_min = (
            ((s.event_minutes or BREAKDOWN_REPAIR_MINUTES) if self.breakdown else s.event_minutes)
            if halt
            else 0.0
        )

    def real(self, tau: float) -> float:
        e = tau * (1 + self.r)
        if self.stop_tau is not None and tau > self.stop_tau:
            e += self.stop_min
        return e

    def tau(self, e: float) -> tuple[float, bool]:
        """Planzeit zur Realzeit e und ob das Fahrzeug außerplanmäßig steht."""
        stopped = False
        if self.stop_tau is not None:
            es = self.stop_tau * (1 + self.r)
            if e < es:
                tau = e / (1 + self.r)
            elif e < es + self.stop_min:
                tau, stopped = self.stop_tau, True
            else:
                tau = (e - self.stop_min) / (1 + self.r)
        else:
            tau = e / (1 + self.r)
        return min(tau, self.duration), stopped

    def resume_minutes(self) -> float | None:
        """Realzeit (min ab Planstart), zu der die Fahrt nach dem Halt weitergeht."""
        if self.stop_tau is None:
            return None
        return self.stop_tau * (1 + self.r) + self.stop_min


def _point(tour: Tour, seq: int) -> Point:
    loc = tour.stops[seq].location
    return (loc.lat, loc.lng)


def _deviation_leg(tour: Tour, clock: _Clock, segments: list[Segment]) -> int | None:
    if tour.scenario.kind != "deviation":
        return None
    tau = tour.scenario.event_at_share * clock.duration
    for seg in segments:
        if seg.kind == "drive" and seg.t0 <= tau <= seg.t1:
            return seg.seq
    drives = [s for s in segments if s.kind == "drive"]
    return drives[len(drives) // 2].seq if drives else None


def _leg_points(tour: Tour, seq: int, deviated: bool) -> list[Point]:
    a, b = _point(tour, seq - 1), _point(tour, seq)
    return [a, offset_midpoint(a, b, DEVIATION_KM), b] if deviated else [a, b]


def _along(points: list[Point], share: float) -> tuple[Point, list[Point]]:
    """Punkt bei Streckenanteil share entlang eines Polygonzugs und der Weg dorthin."""
    lengths = [haversine_km(*p, *q) for p, q in zip(points, points[1:], strict=False)]
    total = sum(lengths) or 1e-9
    target = share * total
    walked: list[Point] = [points[0]]
    for (p, q), length in zip(zip(points, points[1:], strict=False), lengths, strict=True):
        if target <= length:
            pos = lerp(p, q, target / length if length else 1.0)
            walked.append(pos)
            return pos, walked
        target -= length
        walked.append(q)
    return points[-1], walked


def _state_at(
    tour: Tour, segments: list[Segment], tau: float, deviation_seq: int | None
) -> tuple[Point, list[Point], str, int, float, float, float]:
    """Position, gefahrener Weg, Tätigkeit, Stoppindex, Fahrminuten, km, Fahrminuten seit Pause."""
    traveled: list[Point] = [_point(tour, 0)]
    driven_min = 0.0
    since_break = 0.0
    km = 0.0
    activity = "waiting"
    position = _point(tour, 0)
    stop_index = 0
    for seg in segments:
        if seg.t0 > tau:
            break
        end = min(tau, seg.t1)
        if seg.kind == "drive":
            pts = _leg_points(tour, seg.seq, seg.seq == deviation_seq)
            leg_km = tour.stops[seg.seq].distance_from_prev_km
            if seg.seq == deviation_seq:
                leg_km *= 1.25
            share = seg.share0 + (seg.share1 - seg.share0) * (
                (end - seg.t0) / (seg.t1 - seg.t0) if seg.t1 > seg.t0 else 1.0
            )
            position, walked = _along(pts, share)
            if seg.share0 == 0:
                traveled.extend(walked[1:])
            else:
                traveled.append(position)
            km += leg_km * (share - seg.share0)
            driven_min += end - seg.t0
            since_break += end - seg.t0
            activity = "driving"
            stop_index = seg.seq - 1
        elif seg.kind == "break":
            activity = "break"
            if end >= seg.t1:
                since_break = 0.0
        else:
            position = _point(tour, seg.seq)
            stop_index = seg.seq
            kind = tour.stops[seg.seq].kind
            if tau < seg.t1:
                activity = "loading" if kind == "depot_start" else "unloading"
            else:
                activity = "done" if seg.seq == len(tour.stops) - 1 else "driving"
    return position, traveled, activity, stop_index, driven_min, km, since_break


def window_state(arrival: datetime | None, window_end: datetime | None, done: bool) -> str | None:
    if window_end is None or arrival is None:
        return None
    if arrival > window_end:
        return "late"
    if not done and arrival > window_end - timedelta(minutes=15):
        return "risk"
    return "ok"


def estimate_cost(tour: Tour, delay_minutes: float, km_factor: float, wage: float) -> CostBreakdown:
    """Ist-Kosten-Schätzung: km-abhängige Kostenarten skaliert, Personal um die Verspätung.

    Vereinfachung: Die Fahrzeugkosten werden vollständig mit dem km-Faktor skaliert
    (leichte Überschätzung, da der Fixkostenanteil nicht km-abhängig ist).
    """
    p = tour.planned_cost
    fuel = p.fuel_eur * km_factor
    toll = p.toll_eur * km_factor
    vehicle = p.vehicle_eur * km_factor
    labor = p.labor_eur + max(0.0, delay_minutes) / 60 * wage
    return CostBreakdown(
        fuel_eur=round(fuel, 2),
        labor_eur=round(labor, 2),
        toll_eur=round(toll, 2),
        vehicle_eur=round(vehicle, 2),
        total_eur=round(fuel + labor + toll + vehicle, 2),
    )


def evaluate(tour: Tour, at: datetime, config: TmsConfig) -> TourLive:
    segments = timeline(tour)
    clock = _Clock(tour)
    start = tour.planned_start
    e = _minutes(start, at)
    deviation_seq = _deviation_leg(tour, clock, segments)
    planned_path = [_point(tour, k) for k in range(len(tour.stops))]
    if tour.status in (TourStatus.CANCELLED, TourStatus.DRAFT):
        e = -1.0

    if e <= 0:
        tau, stopped = 0.0, False
    else:
        tau, stopped = clock.tau(e)
    position, traveled, activity, stop_index, drive_plan_min, km, since_break = _state_at(
        tour, segments, tau, deviation_seq
    )

    finished = tau >= clock.duration - 1e-6
    # Panne: Fahrzeug steht bis zur Weiterfahrt; die Tour läuft danach verspätet weiter
    broken = clock.breakdown and e > 0 and stopped
    if e <= 0:
        phase = "planned"
    elif finished:
        phase = "completed"
    else:
        phase = "in_progress"
    current_delay = max(0.0, e - tau) if e > 0 else 0.0
    if phase == "completed":
        current_delay = clock.real(clock.duration) - clock.duration
    if stopped and activity == "driving":
        activity = "stopped"

    # GPS: letzte Meldung
    gps_ok = True
    last_update: datetime | None = at if phase != "planned" else None
    events: list[str] = []
    s = tour.scenario
    if s.kind == "gps_lost" and phase == "in_progress":
        loss_e = clock.real(s.event_at_share * clock.duration)
        if e > loss_e:
            gps_ok = (e - loss_e) < config.gps_stale_minutes
            last_update = start + timedelta(minutes=loss_e)
            frozen_tau, _ = clock.tau(loss_e)
            position, traveled, *_ = _state_at(tour, segments, frozen_tau, deviation_seq)
            if not gps_ok:
                events.append("gps_lost")
    if deviation_seq is not None and phase != "planned":
        dev_t0 = next(sg.t0 for sg in segments if sg.kind == "drive" and sg.seq == deviation_seq)
        if tau >= dev_t0:
            events.append("route_deviation")
    if s.kind == "unplanned_stop" and stopped:
        events.append("unplanned_stop")
    if broken:
        events.append("breakdown")

    # Stopps: Ist-Zeiten bzw. ETA
    stops: list[StopState] = []
    for k, stop in enumerate(tour.stops):
        arr_tau = _minutes(start, stop.planned_arrival)
        dep_tau = _minutes(start, stop.planned_departure)
        window = stop.window
        if phase != "planned" and tau >= dep_tau - 1e-6 and not (broken and arr_tau > tau):
            state = "done"
            arrival = start + timedelta(minutes=clock.real(arr_tau))
            departure = start + timedelta(minutes=clock.real(dep_tau))
            delay = clock.real(arr_tau) - arr_tau
        elif phase != "planned" and arr_tau <= tau < dep_tau and not broken:
            state = "current"
            arrival = start + timedelta(minutes=clock.real(arr_tau))
            departure = None
            delay = clock.real(arr_tau) - arr_tau
        elif broken:
            # Stillstand: ETA aus der erwarteten Weiterfahrt (Standzeit eingerechnet)
            state = "open"
            arrival = start + timedelta(minutes=clock.real(arr_tau))
            departure = None
            delay = clock.real(arr_tau) - arr_tau
        else:
            state = "open"
            arrival = stop.planned_arrival + timedelta(minutes=current_delay)
            departure = None
            delay = current_delay
        ws = (
            window_state(arrival, window.end if window else None, state in ("done", "current"))
            if stop.kind == "delivery"
            else None
        )
        stops.append(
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
                state=state,
                arrival=arrival,
                departure=departure,
                delay_minutes=round(delay, 1),
                window_state=ws,
            )
        )

    next_stop = next((st.sequence for st in stops if st.state in ("open", "current")), None)
    eta_end = stops[-1].departure or stops[-1].arrival
    if phase == "completed":
        eta_end = start + timedelta(minutes=clock.real(clock.duration))

    driven_minutes = drive_plan_min * (1 + clock.r)
    since_break_actual = since_break * (1 + clock.r)
    remaining_day = max(0.0, DAILY_DRIVE_LIMIT_MIN - driven_minutes)
    remaining_block = max(0.0, DRIVE_BLOCK_LIMIT_MIN - since_break_actual)

    if phase == "planned":
        state_ = LiveState.PLANNED
    elif phase == "completed":
        state_ = LiveState.ON_TIME
    elif broken:
        state_ = LiveState.CRITICAL
    elif not gps_ok:
        state_ = LiveState.NO_SIGNAL
    elif current_delay >= config.critical_delay_minutes or any(
        st.window_state == "late" for st in stops
    ):
        state_ = LiveState.CRITICAL
    elif (
        current_delay >= config.risk_delay_minutes
        or any(st.window_state == "risk" for st in stops)
        or "route_deviation" in events
    ):
        state_ = LiveState.RISK
    else:
        state_ = LiveState.EN_ROUTE

    driver_status = {
        "waiting": DriverStatus.AVAILABLE,
        "loading": DriverStatus.LOADING,
        "unloading": DriverStatus.LOADING,
        "driving": DriverStatus.DRIVING,
        "break": DriverStatus.BREAK,
        "stopped": DriverStatus.DRIVING,
        "done": DriverStatus.AVAILABLE,
    }[activity]
    if phase == "completed":
        activity, driver_status = "done", DriverStatus.AVAILABLE
    if not gps_ok:
        driver_status = DriverStatus.OFFLINE

    planned_km = tour.distance_km or 1e-9
    projected_km = planned_km + (
        tour.stops[deviation_seq].distance_from_prev_km * 0.25 if deviation_seq is not None else 0
    )
    cost = estimate_cost(tour, current_delay, projected_km / planned_km, config.hourly_wage_eur)

    if phase == "completed":
        traveled = [_point(tour, 0)]
        for k in range(1, len(tour.stops)):
            traveled.extend(_leg_points(tour, k, k == deviation_seq)[1:])
        position = traveled[-1]

    return TourLive(
        tour=tour,
        at=at,
        phase=phase,
        state=state_,
        progress=round(tau / clock.duration, 4) if e > 0 else 0.0,
        position=position,
        last_update=last_update,
        gps_ok=gps_ok,
        delay_minutes=round(current_delay, 1),
        eta_end=eta_end,
        next_stop=next_stop,
        stops=stops,
        driven_km=round(km if phase != "completed" else projected_km, 1),
        driven_minutes=round(driven_minutes, 1),
        remaining_drive_day_minutes=round(remaining_day, 1),
        remaining_drive_block_minutes=round(remaining_block, 1),
        activity=activity,
        driver_status=driver_status,
        estimated_cost=cost,
        planned_path=planned_path,
        traveled_path=traveled,
        events=events,
        since_break_minutes=round(since_break_actual, 1),
        resume_at=(start + timedelta(minutes=clock.resume_minutes() or 0.0) if broken else None),
    )


def classify(
    phase: str,
    broken: bool,
    gps_ok: bool,
    delay: float,
    stops: list[StopState],
    config: TmsConfig,
    events: list[str] | None = None,
) -> LiveState:
    """Ampelstatus nach denselben Regeln für simulierte und gemeldete Touren."""
    events = events or []
    if phase == "planned":
        return LiveState.PLANNED
    if phase == "completed":
        return LiveState.ON_TIME
    if broken or phase == "aborted":
        return LiveState.CRITICAL
    if not gps_ok:
        return LiveState.NO_SIGNAL
    if (
        delay >= config.critical_delay_minutes
        or any(s.window_state == "late" for s in stops)
        or "off_route" in events
        or "duty_overrun" in events
    ):
        return LiveState.CRITICAL
    if (
        delay >= config.risk_delay_minutes
        or any(s.window_state == "risk" for s in stops)
        or "route_deviation" in events
        or "duty_risk" in events
    ):
        return LiveState.RISK
    return LiveState.EN_ROUTE


DRIVER_STATUS_BY_ACTIVITY = {
    "waiting": DriverStatus.AVAILABLE,
    "loading": DriverStatus.LOADING,
    "unloading": DriverStatus.LOADING,
    "driving": DriverStatus.DRIVING,
    "break": DriverStatus.BREAK,
    "stopped": DriverStatus.DRIVING,
    "done": DriverStatus.AVAILABLE,
}


def effective_order_status(
    order_status: OrderStatus, stop: StopState | None, live: TourLive | None
) -> OrderStatus:
    """Operativer Auftragsstatus aus dem Tourenverlauf (Planstatus bleibt gespeichert)."""
    if order_status in (OrderStatus.CANCELLED, OrderStatus.NEW, OrderStatus.OPEN):
        return order_status
    if live is None or stop is None:
        return order_status
    if stop.state == "done":
        return OrderStatus.DELIVERED
    if live.phase == "planned":
        return OrderStatus.ASSIGNED
    if stop.window_state == "late" or live.phase == "aborted":
        return OrderStatus.DELAYED
    if live.activity == "loading" and live.next_stop in (0, None):
        return OrderStatus.PICKUP
    return OrderStatus.IN_TRANSIT
