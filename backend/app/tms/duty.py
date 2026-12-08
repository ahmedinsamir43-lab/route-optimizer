"""Tätigkeitsprotokoll des Fahrers und Auswertung der Lenk-, Ruhe- und Arbeitszeiten.

Rechtsgrundlagen (Orientierung, keine Rechtsberatung):

- VO (EG) Nr. 561/2006: Art. 4 (Begriffe), Art. 6 (Lenkzeiten), Art. 7 (Fahrtunterbrechung),
  Art. 8 (Ruhezeiten).
- Arbeitszeitgesetz (ArbZG): § 3 (werktägliche Arbeitszeit), § 4 (Ruhepausen),
  § 21a (Beschäftigung im Straßentransport).

Das Protokoll entsteht aus Rückmeldungen der Fahrer-App: Tourereignisse (Tourstart, Abfahrt,
Ankunft, Zustellung, Tourabschluss) setzen die Tätigkeit automatisch, der Fahrer kann sie
jederzeit selbst wählen. Tätigkeiten entsprechen den Kategorien des Fahrtenschreibers
(Lenken, andere Arbeiten, Bereitschaft, Fahrtunterbrechung/Ruhezeit; vgl. Art. 34 Abs. 5
VO (EU) Nr. 165/2014). Die Auswertung ersetzt den Fahrtenschreiber nicht; maßgeblich für
Kontrollen sind dessen Aufzeichnungen.

Vereinfachungen (siehe ARCHITECTURE.md, Abschnitt 7b):

- Tägliche Ruhezeit = jede zusammenhängende Ruhe/Pause von mindestens 9 h. Die Aufteilung
  3 h + 9 h (Art. 4 lit. g) wird nicht gesondert erkannt.
- Wöchentliche Ruhezeit = zusammenhängende Ruhe von mindestens 24 h (reduziert) bzw. 45 h.
- Die Zeit vor Beginn des Protokolls gilt als Ruhezeit unbekannter Länge.
- Eine nicht beendete Tätigkeit (außer Ruhe/Pause) gilt nach 15 h als nicht mehr gepflegt;
  die Zeit danach wird als unbekannt (wie Ruhezeit) gewertet und gekennzeichnet.
- Bereitschaft (Wartezeit) zählt weder als Lenk- noch als Arbeitszeit, unterbricht aber
  auch die Lenkzeit nicht (Art. 4 lit. d VO 561/2006; § 21a Abs. 3 ArbZG).
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..timeplan import LOCAL_TZ
from .domain import Driver, DutyEntry, Tour, TourStatus
from .live import _Clock, timeline

ACTIVITIES = ("driving", "work", "available", "break", "rest")
REST_LIKE = frozenset({"break", "rest", "unknown"})

BLOCK_LIMIT = 270.0  # Art. 7: 4,5 h Lenkzeit
BREAK_FULL = 45.0
BREAK_FIRST = 15.0  # Aufteilung 15 + 30 min
BREAK_SECOND = 30.0
DAY_LIMIT = 540.0  # Art. 6 Abs. 1: 9 h
DAY_LIMIT_EXTENDED = 600.0  # höchstens zweimal je Woche 10 h
EXTENSIONS_PER_WEEK = 2
WEEK_LIMIT = 3360.0  # Art. 6 Abs. 2: 56 h
FORTNIGHT_LIMIT = 5400.0  # Art. 6 Abs. 3: 90 h in zwei aufeinanderfolgenden Wochen
DAILY_REST_REGULAR = 660.0  # Art. 4 lit. g: 11 h
DAILY_REST_REDUCED = 540.0  # 9 h, höchstens dreimal zwischen zwei wöchentlichen Ruhezeiten
REDUCED_RESTS_ALLOWED = 3  # Art. 8 Abs. 4
WEEKLY_REST_MIN = 1440.0  # Art. 4 lit. h: reduzierte wöchentliche Ruhezeit 24 h
WEEKLY_REST_INTERVAL_H = 144  # Art. 8 Abs. 6: spätestens nach sechs 24-h-Zeiträumen
SHIFT_WINDOW_H = 24  # Art. 8 Abs. 2
WORK_DAY_LIMIT = 600.0  # § 3 ArbZG: 10 h
WORK_WEEK_LIMIT = 3600.0  # § 21a Abs. 4 ArbZG: 60 h (Durchschnitt 48 h)
WORK_BLOCK_LIMIT = 360.0  # § 4 Satz 3 ArbZG: nicht länger als 6 h ohne Ruhepause
WORK_BREAK_MIN = 15.0  # § 4 Satz 2 ArbZG: Abschnitte von mindestens 15 min
STALE_MINUTES = 900.0
KEEP_DAYS = 35

LABEL = {
    "driving": "Lenken",
    "work": "Andere Arbeit",
    "available": "Bereitschaft",
    "break": "Pause",
    "rest": "Ruhezeit",
    "unknown": "Unbekannt",
}

# Zuordnung zur bisherigen tourbezogenen Tätigkeit (Leitstand, Alarmregeln)
TOUR_ACTIVITY = {
    "driving": "driving",
    "work": "unloading",
    "available": "waiting",
    "break": "break",
    "rest": "break",
}
FROM_TOUR_ACTIVITY = {
    "driving": "driving",
    "unloading": "work",
    "waiting": "available",
    "break": "break",
}


def _min(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 60


@dataclass
class Interval:
    start: datetime
    end: datetime
    activity: str
    source: str

    @property
    def minutes(self) -> float:
        return _min(self.start, self.end)


# --------------------------------------------------------------------------- Protokoll


def record(
    driver: Driver,
    at: datetime,
    activity: str,
    source: str = "driver_app",
    tour_id: str | None = None,
) -> bool:
    """Tätigkeitswechsel eintragen; Rückgabe, ob sich das Protokoll geändert hat."""
    if activity not in ACTIVITIES:
        raise ValueError(f"Unbekannte Tätigkeit: {activity}")
    log = driver.duty_log
    idx = bisect_right([e.at for e in log], at)
    prev = log[idx - 1] if idx > 0 else None
    if prev is not None and prev.activity == activity:
        return False
    nxt = log[idx] if idx < len(log) else None
    if nxt is not None and nxt.activity == activity and nxt.at - at < timedelta(minutes=1):
        return False
    log.insert(idx, DutyEntry(at=at, activity=activity, source=source, tour_id=tour_id))
    prune(driver, at)
    return True


def prune(driver: Driver, now: datetime) -> None:
    """Einträge älter als ``KEEP_DAYS`` entfernen (der letzte davor bleibt als Anfangszustand)."""
    cutoff = now - timedelta(days=KEEP_DAYS)
    log = driver.duty_log
    idx = bisect_right([e.at for e in log], cutoff)
    if idx > 1:
        del log[: idx - 1]


def current_activity(entries: list[DutyEntry], now: datetime) -> DutyEntry | None:
    latest: DutyEntry | None = None
    for e in sorted(entries, key=lambda e: e.at):  # stabil: bei Gleichstand der spätere Eintrag
        if e.at <= now:
            latest = e
    return latest


def tour_entries(tour: Tour, until: datetime) -> list[DutyEntry]:
    """Simulierter Tätigkeitsverlauf einer Demo-Tour (Planablauf mit Szenario-Uhr)."""
    if tour.status in (TourStatus.DRAFT, TourStatus.CANCELLED):
        return []
    start = tour.planned_start
    if start > until:
        return []
    clock = _Clock(tour)
    kinds = {"drive": "driving", "break": "break", "service": "work"}
    out: list[DutyEntry] = []
    last_end = start

    def add(at: datetime, activity: str) -> None:
        if not out or out[-1].activity != activity:
            out.append(DutyEntry(at=at, activity=activity, source="simulated"))

    for seg in timeline(tour):
        at = start + timedelta(minutes=clock.real(seg.t0))
        if at > until:
            return _tag(out, tour.id)
        activity = kinds[seg.kind]
        add(at, activity)
        halt = clock.stop_tau
        if halt is not None and clock.stop_min > 0 and seg.t0 <= halt < seg.t1:
            # ungeplanter Halt bzw. Panne: Stillstand als Bereitschaft (Warten auf Pannenhilfe),
            # danach dieselbe Tätigkeit wie zuvor
            stop_at = start + timedelta(minutes=clock.real(halt))
            resume_at = stop_at + timedelta(minutes=clock.stop_min)
            if stop_at <= until:
                add(stop_at, "available")
            if resume_at <= until:
                add(resume_at, activity)
        last_end = start + timedelta(minutes=clock.real(seg.t1))
    if last_end <= until:
        out.append(DutyEntry(at=last_end, activity="rest", source="simulated"))
    return _tag(out, tour.id)


def _tag(entries: list[DutyEntry], tour_id: str) -> list[DutyEntry]:
    for e in entries:
        e.tour_id = tour_id
    return entries


# --------------------------------------------------------------------------- Auswertung


def intervals(entries: list[DutyEntry], now: datetime) -> list[Interval]:
    """Zeitabschnitte aus den Einträgen (bis ``now``), gleiche Tätigkeiten zusammengefasst."""
    es = sorted((e for e in entries if e.at <= now), key=lambda e: e.at)
    out: list[Interval] = []
    for i, e in enumerate(es):
        end = es[i + 1].at if i + 1 < len(es) else now
        if end <= e.at:
            continue
        parts = [(e.at, end, e.activity, e.source)]
        if e.activity not in REST_LIKE and _min(e.at, end) > STALE_MINUTES:
            cut = e.at + timedelta(minutes=STALE_MINUTES)
            parts = [(e.at, cut, e.activity, e.source), (cut, end, "unknown", "stale")]
        for a, b, act, src in parts:
            if out and out[-1].activity == act and out[-1].end == a:
                out[-1].end = b
            else:
                out.append(Interval(a, b, act, src))
    return out


def _sum(ivs: list[Interval], acts: set[str], lo: datetime, hi: datetime) -> float:
    total = 0.0
    for iv in ivs:
        if iv.activity not in acts:
            continue
        a, b = max(iv.start, lo), min(iv.end, hi)
        if b > a:
            total += _min(a, b)
    return total


def _rest_blocks(ivs: list[Interval]) -> list[tuple[datetime, datetime]]:
    """Zusammenhängende Ruhe-/Pausenabschnitte."""
    blocks: list[tuple[datetime, datetime]] = []
    for iv in ivs:
        if iv.activity not in REST_LIKE:
            continue
        if blocks and blocks[-1][1] == iv.start:
            blocks[-1] = (blocks[-1][0], iv.end)
        else:
            blocks.append((iv.start, iv.end))
    return blocks


def _runs(ivs: list[Interval]) -> list[tuple[str, float]]:
    """Folge (Art, Minuten) mit zusammengefassten Ruheabschnitten ("rest_like")."""
    runs: list[tuple[str, float]] = []
    for iv in ivs:
        kind = "rest_like" if iv.activity in REST_LIKE else iv.activity
        if runs and runs[-1][0] == kind == "rest_like":
            runs[-1] = (kind, runs[-1][1] + iv.minutes)
        else:
            runs.append((kind, iv.minutes))
    return runs


def _clip(ivs: list[Interval], lo: datetime, hi: datetime) -> list[Interval]:
    out = []
    for iv in ivs:
        a, b = max(iv.start, lo), min(iv.end, hi)
        if b > a:
            out.append(Interval(a, b, iv.activity, iv.source))
    return out


def _week_start(t: datetime) -> datetime:
    local = t.astimezone(LOCAL_TZ)
    monday = local.date() - timedelta(days=local.weekday())
    return datetime(monday.year, monday.month, monday.day, tzinfo=LOCAL_TZ)


def _state(value: float, limit: float, warn: float) -> str:
    if value > limit + 0.5:
        return "violation"
    if limit - value <= warn:
        return "warn"
    return "ok"


def _check(
    key: str, label: str, value: float, limit: float, warn: float, basis: str, hint: str = ""
) -> dict[str, object]:
    return {
        "key": key,
        "label": label,
        "value_minutes": round(value, 1),
        "limit_minutes": limit,
        "remaining_minutes": round(max(0.0, limit - value), 1),
        "state": _state(value, limit, warn),
        "basis": basis,
        "hint": hint,
    }


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def evaluate(entries: list[DutyEntry], now: datetime) -> dict[str, object]:
    """Lenk-, Ruhe- und Arbeitszeiten zum Zeitpunkt ``now``."""
    ivs = intervals(entries, now)
    coverage = ivs[0].start if ivs else None
    current = ivs[-1] if ivs else None
    activity = current.activity if current else None
    latest = current_activity(entries, now)
    if latest is not None and (current is None or latest.at >= current.end):
        # soeben gewählte Tätigkeit (Beginn = jetzt) hat noch keine Dauer
        current = Interval(latest.at, now, latest.activity, latest.source)
        activity = latest.activity
    blocks = _rest_blocks(ivs)
    ongoing_rest = blocks[-1] if blocks and blocks[-1][1] == now and activity in REST_LIKE else None
    in_daily_rest = ongoing_rest is not None and _min(*ongoing_rest) >= DAILY_REST_REDUCED
    closed = [b for b in blocks if b is not ongoing_rest]
    daily_rests = [b for b in closed if _min(*b) >= DAILY_REST_REDUCED]
    weekly_rests = [b for b in blocks if _min(*b) >= WEEKLY_REST_MIN]

    # Schicht (Zeitraum seit Ende der letzten täglichen Ruhezeit)
    if in_daily_rest and ongoing_rest is not None:
        shift_end = ongoing_rest[0]
        before = [b for b in daily_rests if b[1] <= shift_end]
        shift_start = before[-1][1] if before else coverage
    else:
        shift_end = now
        shift_start = daily_rests[-1][1] if daily_rests else coverage
    rest_assumed = not daily_rests
    shift_ivs = _clip(ivs, shift_start, shift_end) if shift_start else []

    # Art. 7: Lenkzeit seit der letzten Fahrtunterbrechung
    block, first_part, block_max = 0.0, False, 0.0
    for kind, minutes in _runs(shift_ivs):
        if kind == "driving":
            block += minutes
            block_max = max(block_max, block)
        elif kind == "rest_like":
            if minutes >= BREAK_FULL or (first_part and minutes >= BREAK_SECOND):
                block, first_part = 0.0, False
            elif minutes >= BREAK_FIRST:
                first_part = True
    if in_daily_rest:
        block, first_part = 0.0, False
    if ongoing_rest is not None and not in_daily_rest:
        # laufende Pause: schon erreichte Unterbrechung berücksichtigen
        running = _min(*ongoing_rest)
        if running >= BREAK_FULL or (first_part and running >= BREAK_SECOND):
            block, first_part = 0.0, False
    needed_break = BREAK_SECOND if first_part else BREAK_FULL

    # Art. 6 Abs. 1: Tageslenkzeit und Verlängerungen der laufenden Woche
    week0 = _week_start(now)
    shifts: list[tuple[datetime, datetime]] = []
    cursor = coverage
    for b in daily_rests:
        if cursor is not None and b[0] > cursor:
            shifts.append((cursor, b[0]))
        cursor = b[1]
    extensions = 0
    for a, b in shifts:
        if shift_start is not None and a >= shift_start:
            continue
        if a >= week0 and _sum(ivs, {"driving"}, a, b) > DAY_LIMIT + 0.5:
            extensions += 1
    day_driving = _sum(shift_ivs, {"driving"}, shift_start or now, shift_end)
    day_limit = DAY_LIMIT_EXTENDED if extensions < EXTENSIONS_PER_WEEK else DAY_LIMIT

    # Art. 6 Abs. 2 und 3: Wochen- und Doppelwochenlenkzeit
    week_driving = _sum(ivs, {"driving"}, week0, now)
    prev_week = _sum(ivs, {"driving"}, week0 - timedelta(days=7), week0)
    fortnight = prev_week + week_driving

    # Art. 8: tägliche und wöchentliche Ruhezeit
    last_weekly_end = next((b[1] for b in reversed(weekly_rests) if b[1] <= now), None)
    if ongoing_rest is not None and weekly_rests and weekly_rests[-1] is ongoing_rest:
        last_weekly_end = None if len(weekly_rests) < 2 else weekly_rests[-2][1]
    reduced_used = sum(
        1
        for b in daily_rests
        if DAILY_REST_REDUCED <= _min(*b) < DAILY_REST_REGULAR
        and (last_weekly_end is None or b[0] >= last_weekly_end)
    )
    reduced_allowed = reduced_used < REDUCED_RESTS_ALLOWED
    last_rest = next((b for b in reversed(daily_rests) if b[1] == shift_start), None)
    rest_deadline_regular = rest_deadline_reduced = None
    if shift_start is not None and not in_daily_rest:
        window_end = shift_start + timedelta(hours=SHIFT_WINDOW_H)
        rest_deadline_regular = window_end - timedelta(minutes=DAILY_REST_REGULAR)
        if reduced_allowed:
            rest_deadline_reduced = window_end - timedelta(minutes=DAILY_REST_REDUCED)
    weekly_deadline = (
        last_weekly_end + timedelta(hours=WEEKLY_REST_INTERVAL_H) if last_weekly_end else None
    )

    # ArbZG
    work_day = _sum(shift_ivs, {"driving", "work"}, shift_start or now, shift_end)
    available_day = _sum(shift_ivs, {"available"}, shift_start or now, shift_end)
    breaks_day = sum(m for k, m in _runs(shift_ivs) if k == "rest_like" and m >= WORK_BREAK_MIN)
    work_block = 0.0
    for kind, minutes in _runs(shift_ivs):
        if kind in ("driving", "work"):
            work_block += minutes
        elif kind == "rest_like" and minutes >= WORK_BREAK_MIN:
            work_block = 0.0
    if in_daily_rest:
        work_block = 0.0
    required_breaks = 45.0 if work_day > 540 else 30.0 if work_day > 360 else 0.0
    week_work = _sum(ivs, {"driving", "work"}, week0, now)

    # Prüfungen
    block_check = _check(
        "drive_block",
        "Lenkzeit seit letzter Fahrtunterbrechung",
        block,
        BLOCK_LIMIT,
        30,
        "Art. 7 VO (EG) Nr. 561/2006",
        (
            "Nächste Unterbrechung: 30 min (15 min bereits genommen)"
            if first_part
            else "Nächste Unterbrechung: 45 min (oder 15 + 30 min)"
        ),
    )
    due_at = None
    if activity == "driving" and not in_daily_rest:
        due_at = now + timedelta(minutes=max(0.0, BLOCK_LIMIT - block))
    block_check["due_at"] = _iso(due_at)
    block_check["break_minutes"] = needed_break
    checks = [
        block_check,
        _check(
            "drive_day",
            "Tageslenkzeit",
            day_driving,
            day_limit,
            60,
            "Art. 6 Abs. 1 VO (EG) Nr. 561/2006",
            (
                f"Verlängerung auf 10 h diese Woche noch "
                f"{EXTENSIONS_PER_WEEK - extensions}× möglich"
                if extensions < EXTENSIONS_PER_WEEK
                else "Verlängerungen auf 10 h in dieser Woche ausgeschöpft"
            ),
        ),
        _check(
            "drive_week",
            "Wochenlenkzeit (Mo–So)",
            week_driving,
            WEEK_LIMIT,
            240,
            "Art. 6 Abs. 2 VO (EG) Nr. 561/2006",
        ),
        _check(
            "drive_fortnight",
            "Lenkzeit in zwei Wochen",
            fortnight,
            FORTNIGHT_LIMIT,
            240,
            "Art. 6 Abs. 3 VO (EG) Nr. 561/2006",
            f"Vorwoche {prev_week / 60:.1f} h",
        ),
        _check(
            "work_block",
            "Arbeitszeit ohne Ruhepause",
            work_block,
            WORK_BLOCK_LIMIT,
            30,
            "§ 4 ArbZG",
            f"Ruhepausen heute {round(breaks_day)} min, erforderlich {round(required_breaks)} min",
        ),
        _check(
            "work_day",
            "Arbeitszeit heute",
            work_day,
            WORK_DAY_LIMIT,
            60,
            "§ 3, § 21a ArbZG",
            "Lenken und andere Arbeit; Bereitschaft nicht eingerechnet",
        ),
        _check(
            "work_week",
            "Wochenarbeitszeit",
            week_work,
            WORK_WEEK_LIMIT,
            240,
            "§ 21a Abs. 4 ArbZG",
            "höchstens 60 h, im Durchschnitt 48 h",
        ),
    ]
    rest_state = "ok"
    if rest_deadline_regular is not None:
        latest = rest_deadline_reduced or rest_deadline_regular
        # Art. 8 Abs. 2: maßgeblich ist der rechtzeitige Beginn; eine vor Fristablauf begonnene,
        # noch andauernde Ruhezeit ist kein Verstoß
        if ongoing_rest is not None and ongoing_rest[0] <= latest:
            pass
        elif now > latest:
            rest_state = "violation"
        elif _min(now, latest) <= 60:
            rest_state = "warn"

    violations = [c["label"] for c in checks if c["state"] == "violation"]
    if block_max > BLOCK_LIMIT + 0.5 and block_check["state"] != "violation":
        violations.append("Lenkzeit ohne ausreichende Fahrtunterbrechung (heute)")
    if rest_state == "violation":
        violations.append("Tägliche Ruhezeit nicht rechtzeitig begonnen")
    weekly_begun = (
        ongoing_rest is not None
        and weekly_deadline is not None
        and ongoing_rest[0] <= weekly_deadline
    )
    if weekly_deadline is not None and now > weekly_deadline and not weekly_begun:
        violations.append("Wöchentliche Ruhezeit überfällig")

    window_lo = now - timedelta(hours=24)
    return {
        "at": now.isoformat(),
        "activity": activity,
        "activity_label": LABEL.get(activity or "", "–"),
        "activity_since": _iso(current.start if current else None),
        "activity_source": current.source if current else None,
        "coverage_since": _iso(coverage),
        "in_daily_rest": in_daily_rest,
        "rest_running_minutes": round(_min(*ongoing_rest), 1) if ongoing_rest else 0.0,
        "shift_start": _iso(shift_start),
        "shift_start_assumed": rest_assumed,
        "checks": checks,
        "daily_rest": {
            "state": rest_state,
            "last_minutes": round(_min(*last_rest), 1) if last_rest else None,
            "reduced_used": reduced_used,
            "reduced_allowed": reduced_allowed,
            "latest_start_reduced": _iso(rest_deadline_reduced),
            "latest_start_regular": _iso(rest_deadline_regular),
            "basis": "Art. 8 Abs. 2 und 4 VO (EG) Nr. 561/2006",
        },
        "weekly_rest": {
            "last_end": _iso(last_weekly_end),
            "latest_start": _iso(weekly_deadline),
            "basis": "Art. 8 Abs. 6 VO (EG) Nr. 561/2006",
        },
        "totals": {
            "driving": round(day_driving, 1),
            "work": round(work_day - day_driving, 1),
            "available": round(available_day, 1),
            "breaks": round(breaks_day, 1),
        },
        "violations": violations,
        "timeline": [
            {
                "start": iv.start.isoformat(),
                "end": iv.end.isoformat(),
                "activity": iv.activity,
                "minutes": round(iv.minutes, 1),
                "source": iv.source,
            }
            for iv in _clip(ivs, window_lo, now)
        ],
    }
