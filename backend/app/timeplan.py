"""Zeitliche Restriktionen: Zeitfenster, Lenk- und Ruhezeiten, Schichtlänge, Verkehrsprofil.

Dieses Modul berechnet für eine gegebene Besuchsreihenfolge den exakten Zeitplan
(Ereignissimulation entlang der Tour). Es dient zwei Zwecken:

1. Bewertung von Original- und optimierter Reihenfolge auf identischer Grundlage
   (Kennzahlen, Ersparnis, Verletzungen von Zeitfenstern und Schichtgrenzen).
2. Schätzung der Abfahrtszeiten je Knoten für die iterative, zeitabhängige Optimierung.

Begriffe:
- Zeitfenster [a, b] (hart): Der Bedienbeginn muss in [a, b] liegen. Bei Ankunft vor a
  wartet der Fahrer; ein Bedienbeginn nach b ist unzulässig und wird als Verletzung
  ausgewiesen.
- Lenkzeitunterbrechung nach Art. 7 VO (EG) Nr. 561/2006: Nach höchstens 4,5 h
  Lenkzeit ist eine Unterbrechung von mindestens 45 min einzulegen. Bedienzeiten beim
  Kunden sind „andere Arbeiten“ und unterbrechen die Lenkzeit nicht; eine Wartezeit von
  mindestens Pausendauer wird als Unterbrechung gewertet (Annahme, siehe README).
- Zeitabhängige Fahrzeit: tau_ij(t) = tau_ij(t0) * f(t) / f(t0) mit dem Ganglinienfaktor
  f (Reisezeit relativ zur freien Fahrt). t0 ist der Zeitpunkt, für den Google die
  Matrix berechnet hat; ohne Verkehrslage (TRAFFIC_UNAWARE) gilt f(t0) = 1.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Europe/Berlin")

# Reisezeitfaktoren relativ zur freien Fahrt je Stunde (0–23 Uhr), Stützstellen jeweils zur
# vollen Stunde, dazwischen linear interpoliert. Annahme in Anlehnung an typische
# Verkehrsganglinien mit Morgen- und Nachmittagsspitze (Berufsverkehr); zu verifizieren
# bzw. regional zu kalibrieren (siehe README, Annahme A13).
WEEKDAY_PROFILE: tuple[float, ...] = (
    1.00, 1.00, 1.00, 1.00, 1.00, 1.02,  # 0–5 Uhr
    1.10, 1.30, 1.35, 1.20, 1.12, 1.12,  # 6–11 Uhr
    1.15, 1.15, 1.18, 1.25, 1.35, 1.35,  # 12–17 Uhr
    1.22, 1.12, 1.05, 1.02, 1.00, 1.00,  # 18–23 Uhr
)  # fmt: skip
WEEKEND_PROFILE: tuple[float, ...] = (
    1.00, 1.00, 1.00, 1.00, 1.00, 1.00,
    1.00, 1.00, 1.02, 1.05, 1.08, 1.10,
    1.12, 1.12, 1.10, 1.10, 1.08, 1.06,
    1.05, 1.03, 1.02, 1.00, 1.00, 1.00,
)  # fmt: skip


class SpeedProfile:
    """Tageszeitabhängiges Geschwindigkeitsprofil (als Reisezeitfaktor ausgedrückt)."""

    def __init__(
        self,
        weekday: tuple[float, ...] = WEEKDAY_PROFILE,
        weekend: tuple[float, ...] = WEEKEND_PROFILE,
    ) -> None:
        assert len(weekday) == 24 and len(weekend) == 24
        self.weekday = weekday
        self.weekend = weekend

    def factor(self, moment: datetime) -> float:
        local = moment.astimezone(LOCAL_TZ)
        table = self.weekend if local.weekday() >= 5 else self.weekday
        hour = local.hour + local.minute / 60 + local.second / 3600
        lower = int(hour) % 24
        upper = (lower + 1) % 24
        share = hour - int(hour)
        return table[lower] * (1 - share) + table[upper] * share


@dataclass(frozen=True)
class Window:
    """Hartes Zeitfenster in Sekunden relativ zum Tourstart (None = offen)."""

    start: int | None
    end: int | None
    label_start: str | None = None
    label_end: str | None = None

    @property
    def active(self) -> bool:
        return self.start is not None or self.end is not None


@dataclass(frozen=True)
class TimeConfig:
    start: datetime  # zeitzonenbehaftet
    windows: list[Window]
    breaks_enabled: bool = True
    drive_limit_s: int = 270 * 60
    break_s: int = 45 * 60
    # optional: Arbeitszeit (Lenken, Service) bis zur Pause (§ 4 ArbZG: höchstens 6 h)
    work_limit_s: int | None = None
    # Lenk- bzw. Arbeitszeit seit der letzten Pause zu Beginn (Prognose einer laufenden Tour)
    initial_drive_s: int = 0
    initial_work_s: int = 0
    max_shift_s: int | None = 600 * 60
    max_daily_drive_s: int = 540 * 60
    profile: SpeedProfile | None = None
    base_departure: datetime | None = None  # Gültigkeitszeitpunkt der Matrixfahrzeiten
    base_traffic_aware: bool = False

    def travel_seconds(self, base_seconds: int, departure: datetime) -> int:
        if self.profile is None or base_seconds <= 0:
            return base_seconds
        f = self.profile.factor(departure)
        f0 = (
            self.profile.factor(self.base_departure)
            if self.base_traffic_aware and self.base_departure is not None
            else 1.0
        )
        return round(base_seconds * f / f0)


def parse_hhmm(value: str | None) -> time | None:
    if not value:
        return None
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def window_seconds(start: datetime, value: str | None) -> int | None:
    """Uhrzeit (HH:MM am Tag des Tourstarts) als Sekunden relativ zum Tourstart."""
    clock = parse_hhmm(value)
    if clock is None:
        return None
    local_start = start.astimezone(LOCAL_TZ)
    moment = datetime.combine(local_start.date(), clock, tzinfo=LOCAL_TZ)
    return math.floor((moment - local_start).total_seconds())


@dataclass
class StopTiming:
    node: int
    arrival: datetime
    service_start: datetime
    departure: datetime
    wait_s: int = 0
    late_s: int = 0  # Bedienbeginn nach Fensterende (Verletzung)


@dataclass
class BreakEvent:
    after_position: int  # Pause auf dem Abschnitt nach dem Stopp an dieser Position (0-basiert)
    start: datetime
    duration_s: int


@dataclass
class LegTiming:
    from_node: int
    to_node: int
    departure: datetime
    driving_s: int


@dataclass
class Schedule:
    order: list[int]
    stops: list[StopTiming]
    legs: list[LegTiming]
    breaks: list[BreakEvent] = field(default_factory=list)
    driving_s: int = 0
    waiting_s: int = 0
    break_s: int = 0
    service_s: int = 0
    late_s: int = 0
    window_violations: int = 0
    shift_exceeded: bool = False
    driving_limit_exceeded: bool = False

    @property
    def start(self) -> datetime:
        return self.stops[0].arrival

    @property
    def end(self) -> datetime:
        return self.stops[-1].departure

    @property
    def shift_s(self) -> int:
        return round((self.end - self.start).total_seconds())

    @property
    def paid_s(self) -> int:
        """Bezahlte Arbeitszeit: Schicht ohne Ruhepausen (§ 4 ArbZG, keine Arbeitszeit)."""
        return self.shift_s - self.break_s

    def departure_of(self, node: int) -> datetime:
        for stop in self.stops:
            if stop.node == node:
                return stop.departure
        return self.start


def simulate(
    order: list[int],
    base_duration_s: list[list[int]],
    service_minutes: list[float],
    config: TimeConfig,
) -> Schedule:
    """Ereignissimulation einer Tour in der gegebenen Reihenfolge."""
    t = config.start
    drive_since_break = max(0, min(config.initial_drive_s, config.drive_limit_s))
    work_since_break = max(0, config.initial_work_s)
    if config.work_limit_s is not None:
        work_since_break = min(work_since_break, config.work_limit_s)
    stops: list[StopTiming] = []
    legs: list[LegTiming] = []
    breaks: list[BreakEvent] = []
    totals = {"drive": 0, "wait": 0, "break": 0, "service": 0, "late": 0}
    violations = 0

    for position, node in enumerate(order):
        if position > 0:
            prev = order[position - 1]
            departure = t
            remaining = config.travel_seconds(base_duration_s[prev][node], departure)
            legs.append(LegTiming(prev, node, departure, remaining))
            if (
                config.breaks_enabled
                and config.work_limit_s is not None
                and work_since_break > 0
                and work_since_break + remaining + round(service_minutes[node] * 60)
                > config.work_limit_s
                # nur wenn Fahrt und Service nach der Pause in einen Arbeitsblock passen; sehr
                # lange Abschnitte werden über die Lenkzeitgrenze unterbrochen
                and remaining + round(service_minutes[node] * 60) <= config.work_limit_s
            ):
                # Pause vor der Abfahrt, damit Fahrt und nächster Service in den Arbeitsblock passen
                breaks.append(BreakEvent(position - 1, t, config.break_s))
                t += timedelta(seconds=config.break_s)
                totals["break"] += config.break_s
                drive_since_break = work_since_break = 0
            while config.breaks_enabled and drive_since_break + remaining > config.drive_limit_s:
                part = config.drive_limit_s - drive_since_break
                t += timedelta(seconds=part)
                remaining -= part
                totals["drive"] += part
                breaks.append(BreakEvent(position - 1, t, config.break_s))
                t += timedelta(seconds=config.break_s)
                totals["break"] += config.break_s
                drive_since_break = work_since_break = 0
            t += timedelta(seconds=remaining)
            totals["drive"] += remaining
            drive_since_break += remaining
            work_since_break += remaining

        arrival = t
        window = config.windows[node] if node < len(config.windows) else Window(None, None)
        offset = (arrival - config.start).total_seconds()
        service_start = arrival
        wait = late = 0
        if window.start is not None and offset < window.start:
            wait = round(window.start - offset)  # zu früh: warten bis Fensterbeginn
            service_start = arrival + timedelta(seconds=wait)
        if window.end is not None:
            begin = (service_start - config.start).total_seconds()
            if begin > window.end:
                late = round(begin - window.end)
        if wait >= config.break_s and config.breaks_enabled:
            # Wartezeit ohne Tätigkeit gilt als Fahrtunterbrechung bzw. Ruhepause
            drive_since_break = work_since_break = 0

        service = round(service_minutes[node] * 60)
        work_since_break += service
        departure_time = service_start + timedelta(seconds=service)
        stops.append(StopTiming(node, arrival, service_start, departure_time, wait, late))
        totals["wait"] += wait
        totals["service"] += service
        totals["late"] += late
        violations += 1 if late > 0 else 0
        t = departure_time

    schedule = Schedule(
        order=list(order),
        stops=stops,
        legs=legs,
        breaks=breaks,
        driving_s=totals["drive"],
        waiting_s=totals["wait"],
        break_s=totals["break"],
        service_s=totals["service"],
        late_s=totals["late"],
        window_violations=violations,
    )
    schedule.shift_exceeded = (
        config.max_shift_s is not None and schedule.shift_s > config.max_shift_s
    )
    schedule.driving_limit_exceeded = schedule.driving_s > config.max_daily_drive_s
    return schedule


def time_dependent_transits(
    base_duration_s: list[list[int]],
    service_minutes: list[float],
    config: TimeConfig,
    departure_by_node: dict[int, datetime],
) -> list[list[int]]:
    """Transitzeiten (Bedienzeit am Startknoten + Fahrzeit) für den Löser.

    Die Fahrzeit jeder Kante i->j wird zur geschätzten Abfahrtszeit an Knoten i bewertet
    (aus dem Zeitplan der vorigen Iteration).
    """
    n = len(base_duration_s)
    result = [[0] * n for _ in range(n)]
    for i in range(n):
        departure = departure_by_node.get(i, config.start)
        service = round(service_minutes[i] * 60)
        for j in range(n):
            if i != j:
                result[i][j] = service + config.travel_seconds(base_duration_s[i][j], departure)
    return result
