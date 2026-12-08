"""Operative Befehle: Ereignisse (Control Tower), Fahrer-App, Simulator, Benachrichtigungen,
Benutzer und Einstellungen."""

from __future__ import annotations

import secrets
from datetime import datetime, time, timedelta

from ..timeplan import LOCAL_TZ
from . import duty
from .auth import hash_password
from .commands import TmsError, _get, _store_tour, _transition, is_started
from .dataset import Dataset
from .demo import local_dt
from .domain import (
    ACTIVE_TOUR_STATUSES,
    RELEASED_STATUSES,
    DeviceBinding,
    DeviceRevocation,
    Driver,
    DutyEntry,
    Incident,
    IncidentNote,
    Message,
    OrderStatus,
    Role,
    Scenario,
    StatusChange,
    Tour,
    TourStatus,
    User,
    VehicleAvailability,
)
from .execution import (
    ExecutionError,
    add_ping,
    arrive,
    complete,
    evaluate_tour,
    fail,
    freeze,
    set_activity,
    set_resume_plan,
    start_tour,
    sync_order_status,
    take_over,
)
from .live import TourLive
from .runtime import Actor, SimClock, Snapshot
from .schemas import (
    DriverIncidentIn,
    IncidentActionIn,
    ScenarioIn,
    UserIn,
    UserPatch,
)

MAX_RESOLVED_INCIDENTS = 100

# =========================================================================== Ereignisse


def merge_incidents(ds: Dataset, alerts: list[dict[str, object]]) -> list[dict[str, object]]:
    """Regelereignisse mit gespeichertem Bearbeitungsstand zusammenführen.

    Aktive Regeln erscheinen immer; gespeicherte, aber nicht mehr aktive Regelereignisse
    gelten als erledigt. Meldungen der Fahrer bleiben bis zur Erledigung offen.
    """
    out: list[dict[str, object]] = []
    active_ids = set()
    for alert in alerts:
        aid = str(alert["id"])
        active_ids.add(aid)
        stored = ds.incidents.get(aid)
        status = stored.status if stored else "open"
        if stored and stored.status == "resolved":
            status = "open"  # erneut aufgetreten
        out.append(
            {
                **alert,
                "status": status,
                "assignee": stored.assignee if stored else None,
                "notes": [n.model_dump(mode="json") for n in stored.notes] if stored else [],
                "source": "rule",
                "active": True,
                "first_seen": stored.first_seen.isoformat() if stored else alert["at"],
            }
        )
    for inc in ds.incidents.values():
        if inc.id in active_ids:
            continue
        auto_resolved = inc.source == "rule" and inc.status != "resolved"
        out.append(
            {
                "id": inc.id,
                "kind": inc.kind,
                "severity": inc.severity,
                "title": inc.title,
                "message": inc.message,
                "at": inc.updated_at.isoformat(),
                "tour_id": inc.tour_id,
                "vehicle_id": inc.vehicle_id,
                "driver_id": inc.driver_id,
                "order_id": inc.order_id,
                "recommendations": [],
                "simulated": ds.simulated,
                "status": "resolved" if auto_resolved else inc.status,
                "assignee": inc.assignee,
                "notes": [n.model_dump(mode="json") for n in inc.notes],
                "source": inc.source,
                "active": inc.source == "driver_report" and inc.status != "resolved",
                "first_seen": inc.first_seen.isoformat(),
                "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
            }
        )
    rank = {"critical": 0, "warning": 1, "info": 2}
    order = {"open": 0, "acknowledged": 1, "in_progress": 2, "resolved": 3}
    out.sort(
        key=lambda e: (
            order.get(str(e["status"]), 9),
            rank.get(str(e["severity"]), 9),
            str(e["id"]),
        )
    )
    return out


def incident_action(
    s: Snapshot,
    incident_id: str,
    data: IncidentActionIn,
    alerts: list[dict[str, object]],
    actor: Actor,
) -> Incident:
    ds = s.dataset
    inc = ds.incidents.get(incident_id)
    if inc is None:
        alert = next((a for a in alerts if a["id"] == incident_id), None)
        if alert is None:
            raise TmsError("Ereignis nicht gefunden oder nicht mehr aktiv", 404)
        inc = Incident(
            id=incident_id,
            kind=str(alert["kind"]),
            severity=str(alert["severity"]),
            title=str(alert["title"]),
            message=str(alert["message"]),
            tour_id=alert.get("tour_id"),  # type: ignore[arg-type]
            order_id=alert.get("order_id"),  # type: ignore[arg-type]
            vehicle_id=alert.get("vehicle_id"),  # type: ignore[arg-type]
            driver_id=alert.get("driver_id"),  # type: ignore[arg-type]
            first_seen=s.now,
            updated_at=s.now,
        )
    target = {
        "acknowledge": "acknowledged",
        "start": "in_progress",
        "resolve": "resolved",
        "reopen": "open",
    }.get(data.action)
    if target is not None:
        inc.status = target
        inc.resolved_at = s.now if target == "resolved" else None
        inc.notes.append(
            IncidentNote(
                at=s.now,
                user=actor.user,
                text=f"Status: {target}" + (f" – {data.note}" if data.note else ""),
            )
        )
    if data.action == "assign":
        inc.assignee = data.assignee or None
        inc.notes.append(
            IncidentNote(at=s.now, user=actor.user, text=f"zugewiesen an {inc.assignee or '–'}")
        )
    if data.action == "note":
        if not data.note:
            raise TmsError("Notiz ist leer", 422)
        inc.notes.append(IncidentNote(at=s.now, user=actor.user, text=data.note))
    inc.updated_at = s.now
    ds.incidents[inc.id] = inc
    _trim_incidents(s)
    s.mark("incidents", inc)
    s.audit["entity_id"] = inc.id
    s.audit["detail"] = f"{data.action}: {inc.title}"
    return inc


def _trim_incidents(s: Snapshot) -> None:
    resolved = sorted(
        (i for i in s.dataset.incidents.values() if i.status == "resolved"),
        key=lambda i: i.updated_at,
    )
    for inc in resolved[: max(0, len(resolved) - MAX_RESOLVED_INCIDENTS)]:
        del s.dataset.incidents[inc.id]
        s.mark("incidents", None, inc.id)


# =========================================================================== Fahrer-App


UPCOMING_DAYS = 2
MAX_OFFLINE_HOURS = 24  # ältere Rückmeldungen aus dem Offline-Puffer werden begrenzt
DUTY_DEMO_DAYS = 15


def driver_tours(s: Snapshot, driver_id: str) -> list[Tour]:
    """Touren des Fahrers: heute, laufende der Vortage, freigegebene der nächsten Tage."""
    ds = s.dataset
    today = ds.day
    midnight = datetime.combine(today, time(0), tzinfo=LOCAL_TZ)

    def visible(t: Tour) -> bool:
        if t.driver_id != driver_id or t.status in (TourStatus.DRAFT, TourStatus.CANCELLED):
            return False
        day = t.service_date
        if day == today:
            return True
        if day < today:  # laufende bzw. über Mitternacht reichende Touren des Vortags
            return t.status == TourStatus.IN_PROGRESS or t.planned_end > midnight
        return day <= today + timedelta(days=UPCOMING_DAYS) and t.status in RELEASED_STATUSES

    return sorted((t for t in ds.tours.values() if visible(t)), key=lambda t: t.planned_start)


def _driver_tour(s: Snapshot, tour_id: str, driver_id: str | None) -> Tour:
    tour = _get(s.dataset.tours, tour_id, "Tour")
    if driver_id is not None and tour.driver_id != driver_id:
        raise TmsError("Tour ist einem anderen Fahrer zugeordnet", 403)
    if tour.status in (TourStatus.DRAFT, TourStatus.CANCELLED):
        raise TmsError("Tour ist nicht freigegeben", 409)
    # Arbeitskopie: wird erst nach erfolgreicher Aktion übernommen (_save)
    tour = tour.model_copy(deep=True)
    if tour.execution.mode == "simulated":
        # Demo: ab der ersten Rückmeldung gelten die Meldungen statt der Simulation
        take_over(tour, s.now, s.config)
    return tour


def _tour_floor(tour: Tour) -> datetime | None:
    times = [tour.execution.started_at] + [
        t for st in tour.stops for t in (st.actual_arrival, st.actual_departure)
    ]
    known = [t for t in times if t is not None]
    return max(known) if known else None


def event_time(s: Snapshot, at: datetime | None, tour: Tour | None = None) -> datetime:
    """Zeitpunkt einer Fahrerrückmeldung.

    Im Betrieb gilt der Zeitstempel des Geräts (Offline-Puffer: Meldungen werden nach einem
    Funkloch nachgesendet), begrenzt auf [jetzt - 24 h, jetzt] und nicht vor dem letzten
    Ereignis der Tour. Mit steuerbarer Simulationsuhr gilt immer deren Zeit.
    """
    if at is None or getattr(s.clock, "simulated_time", False):
        t = s.now
    else:
        if at.tzinfo is None:
            at = at.replace(tzinfo=LOCAL_TZ)
        t = min(s.now, max(s.now - timedelta(hours=MAX_OFFLINE_HOURS), at))
    if tour is not None:
        floor = _tour_floor(tour)
        if floor is not None and t < floor:
            t = min(s.now, floor)
    return t


def _save(s: Snapshot, tour: Tour) -> None:
    """Arbeitskopie übernehmen; bei der Übernahme einer Demo-Tour den simulierten
    Tätigkeitsverlauf bis jetzt in das Protokoll des Fahrers schreiben."""
    original = s.dataset.tours.get(tour.id)
    if (
        original is not None
        and original.execution.mode == "simulated"
        and tour.execution.mode == "reported"
    ):
        driver = s.dataset.drivers.get(tour.driver_id or "")
        if driver is not None:
            for e in duty.tour_entries(original, s.now):
                duty.record(driver, e.at, e.activity, "simulated", tour.id)
            s.mark("drivers", driver)
    _store_tour(s, tour)


def _duty(s: Snapshot, tour: Tour, at: datetime, activity: str) -> None:
    driver = s.dataset.drivers.get(tour.driver_id or "")
    if driver is not None and duty.record(driver, at, activity, "tour", tour.id):
        s.mark("drivers", driver)


def _run(fn, *args):  # type: ignore[no-untyped-def]  # noqa: ANN001, ANN202
    try:
        return fn(*args)
    except ExecutionError as exc:
        raise TmsError(str(exc), 409) from exc


def _sync_orders_on_start(s: Snapshot, tour: Tour, at: datetime) -> None:
    for st in tour.stops:
        order = s.dataset.orders.get(st.order_id or "")
        if order is None:
            continue
        if order.status == OrderStatus.ASSIGNED:
            _transition(order, OrderStatus.PICKUP, at, f"Verladung Tour {tour.number}")
            s.mark("orders", order)


def _sync_orders_departed(s: Snapshot, tour: Tour, at: datetime) -> None:
    for st in tour.stops:
        order = s.dataset.orders.get(st.order_id or "")
        if order is not None and order.status == OrderStatus.PICKUP:
            _transition(order, OrderStatus.IN_TRANSIT, at, "unterwegs")
            s.mark("orders", order)


def driver_start(
    s: Snapshot, tour_id: str, driver_id: str | None, at: datetime | None = None
) -> Tour:
    tour = _driver_tour(s, tour_id, driver_id)
    t = event_time(s, at, tour)
    _run(start_tour, tour, t)
    _sync_orders_on_start(s, tour, t)
    vehicle = s.dataset.vehicles.get(tour.vehicle_id or "")
    if vehicle is not None and vehicle.availability == VehicleAvailability.AVAILABLE:
        vehicle.availability = VehicleAvailability.IN_USE
        s.mark("vehicles", vehicle)
    _save(s, tour)
    _duty(s, tour, t, "work")  # Beladen, Abfahrtskontrolle
    return tour


def driver_arrive(
    s: Snapshot, tour_id: str, stop_id: str, driver_id: str | None, at: datetime | None = None
) -> Tour:
    tour = _driver_tour(s, tour_id, driver_id)
    t = event_time(s, at, tour)
    _run(arrive, tour, stop_id, t)
    _save(s, tour)
    _duty(s, tour, t, "work")  # Entladen
    return tour


def driver_complete(
    s: Snapshot,
    tour_id: str,
    stop_id: str,
    driver_id: str | None,
    pod: str | None,
    note: str | None,
    at: datetime | None = None,
) -> Tour:
    tour = _driver_tour(s, tour_id, driver_id)
    t = event_time(s, at, tour)
    stop = _run(complete, tour, stop_id, t, pod, note)
    if stop.kind == "depot_start":
        _sync_orders_departed(s, tour, t)
    order = s.dataset.orders.get(stop.order_id or "")
    if order is not None:
        if order.status == OrderStatus.PICKUP:
            _transition(order, OrderStatus.IN_TRANSIT, t, "unterwegs")
        sync_order_status(order, stop, t, tour.number)
        s.mark("orders", order)
    if tour.status == TourStatus.COMPLETED:
        vehicle = s.dataset.vehicles.get(tour.vehicle_id or "")
        if vehicle is not None and vehicle.availability == VehicleAvailability.IN_USE:
            vehicle.availability = VehicleAvailability.AVAILABLE
            s.mark("vehicles", vehicle)
    _save(s, tour)
    # Abfahrt bzw. Weiterfahrt; nach Tourabschluss beginnt die Ruhezeit (änderbar in der App)
    _duty(s, tour, t, "rest" if tour.status == TourStatus.COMPLETED else "driving")
    return tour


def driver_fail(
    s: Snapshot,
    tour_id: str,
    stop_id: str,
    driver_id: str | None,
    reason: str,
    at: datetime | None = None,
) -> Tour:
    tour = _driver_tour(s, tour_id, driver_id)
    t = event_time(s, at, tour)
    stop = _run(fail, tour, stop_id, t, reason)
    order = s.dataset.orders.get(stop.order_id or "")
    if order is not None:
        if order.status == OrderStatus.PICKUP:
            _transition(order, OrderStatus.IN_TRANSIT, t, "unterwegs")
        sync_order_status(order, stop, t, tour.number)
        s.mark("orders", order)
    _save(s, tour)
    _duty(s, tour, t, "driving")
    return tour


def driver_positions(
    s: Snapshot,
    tour_id: str,
    driver_id: str | None,
    points: list[tuple[float, float, datetime | None]],
    source: str,
) -> bool:
    """Positionsmeldungen (einzeln oder aus dem Offline-Puffer nachgesendet) speichern."""
    tour = _get(s.dataset.tours, tour_id, "Tour")
    if driver_id is not None and tour.driver_id != driver_id:
        raise TmsError("Tour ist einem anderen Fahrer zugeordnet", 403)
    if (
        tour.execution.mode == "simulated"
        and isinstance(s.clock, SimClock)
        and evaluate_tour(tour, s.now, s.config).phase == "in_progress"
    ):
        # Demo: Mit eingeschaltetem GPS übernimmt der Fahrer die laufende simulierte Tour
        tour = _driver_tour(s, tour_id, driver_id)
        _save(s, tour)
    if tour.execution.mode != "reported":
        raise TmsError("Positionsmeldungen erst nach Tourstart in der Fahrer-App", 409)
    ex = tour.execution
    end = ex.completed_at or ex.aborted_at
    persist = False
    accepted = 0
    for lat, lng, at in points:
        t = event_time(s, at)
        if ex.started_at is not None and t < ex.started_at:
            continue
        if tour.status not in (TourStatus.IN_PROGRESS, TourStatus.ABORTED) and (
            end is None or t > end
        ):
            continue
        persist = add_ping(tour, t, lat, lng, source) or persist
        accepted += 1
    if accepted == 0 and tour.status not in (TourStatus.IN_PROGRESS, TourStatus.ABORTED):
        raise TmsError("Tour ist nicht in Ausführung", 409)
    if persist or len(points) > 1:
        tour.rev += 1
        _store_tour(s, tour)
    return persist


def driver_position(
    s: Snapshot,
    tour_id: str,
    driver_id: str | None,
    lat: float,
    lng: float,
    source: str,
    at: datetime | None = None,
) -> bool:
    return driver_positions(s, tour_id, driver_id, [(lat, lng, at)], source)


def driver_activity(
    s: Snapshot, tour_id: str, driver_id: str | None, activity: str, at: datetime | None = None
) -> Tour:
    tour = _driver_tour(s, tour_id, driver_id)
    if tour.status != TourStatus.IN_PROGRESS:
        raise TmsError("Tour ist nicht in Ausführung", 409)
    t = event_time(s, at)
    set_activity(tour, t, activity)
    _save(s, tour)
    _duty(s, tour, t, duty.FROM_TOUR_ACTIVITY[activity])
    return tour


def _running_tour(s: Snapshot, driver_id: str) -> Tour | None:
    return next(
        (
            t
            for t in s.dataset.tours.values()
            if t.driver_id == driver_id
            and t.status == TourStatus.IN_PROGRESS
            and t.execution.mode == "reported"
        ),
        None,
    )


def duty_set(s: Snapshot, driver_id: str, activity: str, at: datetime | None, source: str) -> None:
    """Tätigkeit des Fahrers setzen (auch außerhalb einer Tour, z. B. Ruhezeit)."""
    driver = _get(s.dataset.drivers, driver_id, "Fahrer")
    t = event_time(s, at)
    if duty.record(driver, t, activity, source):
        s.mark("drivers", driver)
    tour = _running_tour(s, driver_id)
    if tour is None and isinstance(s.clock, SimClock):
        # Demo: Wer während einer simulierten Tour selbst meldet, übernimmt die Tour
        sim = next(
            (
                t
                for t in driver_tours(s, driver_id)
                if t.execution.mode == "simulated"
                and evaluate_tour(t, s.now, s.config).phase == "in_progress"
            ),
            None,
        )
        if sim is not None:
            tour = _driver_tour(s, sim.id, driver_id)
            _save(s, tour)
    if tour is not None:
        tour_activity = duty.TOUR_ACTIVITY[activity]
        if tour.execution.activity != tour_activity:
            set_activity(tour, t, tour_activity)
            _store_tour(s, tour)


def duty_entries(s: Snapshot, driver_id: str) -> tuple[list[DutyEntry], bool]:
    """Protokoll des Fahrers; in der Demo ergänzt um den simulierten Verlauf der Touren."""
    ds = s.dataset
    driver = _get(ds.drivers, driver_id, "Fahrer")
    entries = list(driver.duty_log)
    simulated = False
    if isinstance(s.clock, SimClock):
        since = s.now - timedelta(days=DUTY_DEMO_DAYS)
        for t in [*ds.history_tours, *ds.tours.values()]:
            if (
                t.driver_id == driver_id
                and t.execution.mode == "simulated"
                and since <= t.planned_start <= s.now
            ):
                derived = duty.tour_entries(t, s.now)
                entries.extend(derived)
                simulated = simulated or bool(derived)
    entries.sort(key=lambda e: e.at)
    return entries, simulated


def duty_view(s: Snapshot, driver_id: str) -> dict[str, object]:
    entries, simulated = duty_entries(s, driver_id)
    driver = s.dataset.drivers[driver_id]
    result = duty.evaluate(entries, s.now)
    result["driver"] = {"id": driver.id, "name": driver.name}
    result["simulated"] = simulated
    return result


def driver_incident(
    s: Snapshot,
    tour_id: str,
    driver_id: str | None,
    data: DriverIncidentIn,
    actor: Actor,
) -> Incident:
    ds = s.dataset
    tour = _driver_tour(s, tour_id, driver_id)
    t = event_time(s, data.at, tour)
    labels = {
        "breakdown": "Fahrzeugausfall (Fahrermeldung)",
        "delay": "Verzögerung (Fahrermeldung)",
        "access": "Zufahrt/Annahme nicht möglich",
        "damage": "Ladungsschaden",
        "accident": "Unfall (Fahrermeldung)",
        "other": "Meldung des Fahrers",
    }
    critical = data.kind in ("breakdown", "accident")
    # Eine Panne bricht die Tour nicht ab: Die Disposition wird kritisch informiert, die Tour
    # läuft nach der Behebung mit Verspätung weiter (Ankunft/Zustellung wie gewohnt melden).
    number = ds.next_number("incident")
    inc = Incident(
        id=f"R-{number:04d}",
        kind=f"driver_{data.kind}",
        severity="critical" if critical else "warning",
        title=labels[data.kind],
        message=f"{tour.number}: {data.message}",
        tour_id=tour.id,
        vehicle_id=tour.vehicle_id,
        driver_id=tour.driver_id,
        source="driver_report",
        first_seen=t,
        updated_at=s.now,
        notes=[IncidentNote(at=t, user=actor.user, text=data.message)],
    )
    ds.incidents[inc.id] = inc
    s.mark("incidents", inc)
    s.audit["entity_id"] = inc.id
    return inc


def driver_view(s: Snapshot, tour: Tour, live: TourLive) -> dict[str, object]:
    ds = s.dataset
    if tour.execution.mode == "simulated" and live.phase != "planned":
        # Demo: simulierten Fortschritt anzeigen (nur Darstellung, gespeichert wird nichts)
        tour = tour.model_copy(deep=True)
        take_over(tour, s.now, s.config)
    by_seq = {x.sequence: x for x in live.stops}
    stops = []
    for k, st in enumerate(tour.stops):
        order = ds.orders.get(st.order_id or "")
        customer = ds.customers.get(order.customer_id) if order else None
        state = by_seq.get(k)
        stops.append(
            {
                "id": st.id,
                "sequence": k,
                "kind": st.kind,
                "name": st.location.name,
                "address": st.location.address,
                "city": st.location.city,
                "lat": st.location.lat,
                "lng": st.location.lng,
                "planned_arrival": st.planned_arrival.isoformat(),
                "eta": state.arrival.isoformat() if state and state.arrival else None,
                "window_start": st.window.start.isoformat() if st.window else None,
                "window_end": st.window.end.isoformat() if st.window else None,
                "service_minutes": st.service_minutes,
                "exec_status": st.exec_status,
                "actual_arrival": st.actual_arrival.isoformat() if st.actual_arrival else None,
                "actual_departure": st.actual_departure.isoformat()
                if st.actual_departure
                else None,
                "order_number": order.number if order else None,
                "customer": customer.name if customer else None,
                "contact": customer.phone if customer else None,
                "pallets": order.pallets if order else None,
                "weight_kg": order.weight_kg if order else None,
                "reference": order.reference if order else None,
                "requirements": order.requirements if order else [],
                "notes": order.notes if order else None,
                "pod_name": st.pod_name,
                "exec_note": st.exec_note,
            }
        )
    vehicle = ds.vehicles.get(tour.vehicle_id or "")
    return {
        "id": tour.id,
        "number": tour.number,
        "status": tour.status.value,
        "mode": tour.execution.mode,
        "phase": live.phase,
        "planned_start": tour.planned_start.isoformat(),
        "planned_end": tour.planned_end.isoformat(),
        "eta_end": live.eta_end.isoformat() if live.eta_end else None,
        "delay_minutes": live.delay_minutes,
        "vehicle": {"id": vehicle.id, "plate": vehicle.plate, "type": vehicle.type.label}
        if vehicle
        else None,
        "depot": ds.depots[tour.depot_id].name,
        "activity": tour.execution.activity,
        "started_at": tour.execution.started_at.isoformat() if tour.execution.started_at else None,
        "aborted": tour.status == TourStatus.ABORTED,
        "remaining_drive_block_minutes": live.remaining_drive_block_minutes,
        "remaining_drive_day_minutes": live.remaining_drive_day_minutes,
        "breaks": [
            {"after_sequence": b.after_sequence, "start": b.start.isoformat(), "minutes": b.minutes}
            for b in tour.breaks
        ],
        "stops": stops,
        "notes": tour.notes,
        "simulated": tour.simulated,
    }


# =========================================================================== Simulator


def sim_control(clock: SimClock, action: str, speed: float | None, hhmm: str | None) -> None:
    if not clock.controllable:
        raise TmsError("Die Demo läuft in Echtzeit; die Uhr ist nicht steuerbar", 409)
    if action == "start":
        clock.start()
    elif action == "pause":
        clock.pause()
    elif action == "speed":
        if speed is None:
            raise TmsError("Tempo fehlt", 422)
        clock.set_speed(speed)
    elif action == "time":
        if hhmm is None:
            raise TmsError("Uhrzeit fehlt", 422)
        target = local_dt(clock.day, hhmm)
        if target <= clock.now():
            raise TmsError(
                "Zeitsprung nur vorwärts möglich – für einen Neubeginn die Demo zurücksetzen", 422
            )
        if target > local_dt(clock.day, "23:00"):
            raise TmsError("Simulation endet um 23:00 Uhr", 422)
        running = clock.running
        clock.set_time(target)
        clock.running = running


SCENARIOS = {
    "traffic": lambda m: Scenario(kind="delay", final_delay_minutes=m or 30.0),
    "breakdown": lambda m: Scenario(kind="breakdown", event_minutes=m or 75.0),
    "gps_lost": lambda m: Scenario(kind="gps_lost", final_delay_minutes=2.0),
    "unplanned_stop": lambda m: Scenario(
        kind="unplanned_stop", event_minutes=m or 25.0, final_delay_minutes=m or 25.0
    ),
    "deviation": lambda m: Scenario(kind="deviation", final_delay_minutes=m or 12.0),
    "clear": lambda m: Scenario(),
}


#: Vorlauf, nach dem ein eingespieltes Ereignis bei einer laufenden Tour eintritt (min)
SCENARIO_LEAD_MINUTES = 0.25


def inject_scenario(s: Snapshot, tour_id: str, data: ScenarioIn) -> Tour:
    """Ereignis in eine simulierte Demotour einspielen (nur Demo)."""
    ds = s.dataset
    if not ds.simulated:
        raise TmsError("Szenarien sind nur in der Demo verfügbar", 403)
    tour = _get(ds.tours, tour_id, "Tour")
    if tour.status not in ACTIVE_TOUR_STATUSES or tour.status == TourStatus.DRAFT:
        raise TmsError("Nur freigegebene oder laufende Touren", 409)
    if tour.execution.mode != "simulated":
        raise TmsError("Tour wird über die Fahrer-App gemeldet – keine Simulation mehr", 409)
    vehicle = _get(ds.vehicles, tour.vehicle_id, "Fahrzeug")
    scenario = SCENARIOS[data.kind](data.minutes)
    if not is_started(tour, s.now, s.config):
        scenario.event_at_share = 0.3
        tour.scenario = scenario
    else:
        live, remaining = freeze(tour, s.now, s.config)
        if live.phase in ("completed", "aborted"):
            raise TmsError("Tour ist bereits beendet bzw. ausgefallen", 409)
        set_resume_plan(tour, vehicle.type, s.now, s.config, remaining)
        resume = tour.execution.resume
        if resume is not None:
            # Ereignis zeitnah sichtbar machen: rund 15 s nach dem Einspielen (Realzeit-Demo),
            # unabhängig von der Restdauer der Tour; Abweichungen brauchen eine Fahrstrecke
            span = (
                (resume.stops[-1].departure - resume.at).total_seconds() / 60 if resume.stops else 0
            )
            soon = SCENARIO_LEAD_MINUTES / max(span, 1.0)
            scenario.event_at_share = min(0.02, soon) if data.kind != "deviation" else 0.05
            resume.scenario = scenario
    tour.rev += 1
    tour.history.append(StatusChange(at=s.now, status="scenario", note=f"Simulation: {data.kind}"))
    _store_tour(s, tour)
    s.audit["detail"] = f"Szenario {data.kind}"
    return tour


# =========================================================================== Benachrichtigung


def _span(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest} min" if hours else f"{rest} min"


def notification_draft(s: Snapshot, order_id: str) -> dict[str, object]:
    ds = s.dataset
    order = _get(ds.orders, order_id, "Auftrag")
    customer = ds.customers[order.customer_id]
    tour = ds.tours.get(order.tour_id or "")
    eta = None
    if tour is not None:
        live = evaluate_tour(tour, s.now, s.config)
        st = next((x for x in live.stops if x.order_id == order.id), None)
        eta = st.arrival if st else None
    w = order.delivery_window
    greeting = f"Guten Tag {customer.contact_name}," if customer.contact_name else "Guten Tag,"
    planned = None
    if tour is not None:
        stop = next((x for x in tour.stops if x.order_id == order.id), None)
        planned = stop.planned_arrival if stop else None
    late_by = round((eta - planned).total_seconds() / 60) if eta and planned else 0
    if eta is not None and (eta > w.end or late_by >= 15):
        subject = f"Lieferverzögerung Auftrag {order.number}"
        body = (
            f"{greeting}\n\nIhre Lieferung {order.number}"
            + (f" (Ihre Referenz {order.reference})" if order.reference else "")
            + f" nach {order.delivery.city} trifft voraussichtlich um "
            f"{eta.astimezone(LOCAL_TZ):%H:%M} Uhr ein"
            + (f" (rund {_span(late_by)} später als geplant)" if late_by >= 5 else "")
            + (
                " und damit nach dem vereinbarten Zeitfenster "
                if eta > w.end
                else " und damit innerhalb des vereinbarten Zeitfensters "
            )
            + f"({w.start.astimezone(LOCAL_TZ):%H:%M}–{w.end.astimezone(LOCAL_TZ):%H:%M} Uhr).\n"
            "Wir bitten die Verzögerung zu entschuldigen und informieren Sie bei weiteren "
            "Änderungen.\n\n"
            "Mit freundlichen Grüßen\nIhre Disposition"
        )
    elif eta is not None:
        subject = f"Voraussichtliche Ankunft Auftrag {order.number}"
        body = (
            f"{greeting}\n\nIhre Lieferung {order.number} nach {order.delivery.city} trifft "
            f"voraussichtlich um {eta.astimezone(LOCAL_TZ):%H:%M} Uhr ein (Zeitfenster "
            f"{w.start.astimezone(LOCAL_TZ):%H:%M}–{w.end.astimezone(LOCAL_TZ):%H:%M} Uhr).\n\n"
            "Mit freundlichen Grüßen\nIhre Disposition"
        )
    else:
        subject = f"Auftragsbestätigung {order.number}"
        body = (
            f"{greeting}\n\nwir bestätigen Ihren Auftrag {order.number} zur Lieferung nach "
            f"{order.delivery.city} am {w.start.astimezone(LOCAL_TZ):%d.%m.%Y} zwischen "
            f"{w.start.astimezone(LOCAL_TZ):%H:%M} und {w.end.astimezone(LOCAL_TZ):%H:%M} Uhr.\n\n"
            "Mit freundlichen Grüßen\nIhre Disposition"
        )
    return {
        "order_id": order.id,
        "to": customer.email,
        "subject": subject,
        "body": body,
        "eta": eta.isoformat() if eta else None,
        "planned_arrival": planned.isoformat() if planned else None,
        "phone": customer.phone,
        "contact_name": customer.contact_name,
        "channel": "E-Mail (Versand nicht angebunden – Text kopieren)",
        "sent": [h.model_dump(mode="json") for h in order.history if h.status == "notified"],
    }


def mark_notified(s: Snapshot, order_id: str, subject: str | None) -> None:
    order = _get(s.dataset.orders, order_id, "Auftrag")
    order.history.append(
        StatusChange(
            at=s.now, status="notified", note=f"Kunde informiert: {subject or 'Nachricht'}"
        )
    )
    s.mark("orders", order)
    s.audit["entity_id"] = order.id


# =========================================================================== Benutzer


def _check_role_driver(ds: Dataset, role: str, driver_id: str | None) -> None:
    if role == Role.DRIVER and not driver_id:
        raise TmsError("Für die Rolle Fahrer ist eine Fahrerzuordnung erforderlich", 422)
    if driver_id is not None and driver_id not in ds.drivers:
        raise TmsError("Fahrer nicht gefunden", 422)


def create_user(s: Snapshot, data: UserIn) -> User:
    ds = s.dataset
    email = data.email.lower()
    if any(u.email == email for u in ds.users.values()):
        raise TmsError("E-Mail-Adresse ist bereits vergeben", 409)
    if not data.password:
        raise TmsError("Initialpasswort erforderlich (mind. 10 Zeichen)", 422)
    _check_role_driver(ds, data.role, data.driver_id)
    uid = f"U-{ds.next_number('user'):03d}"
    while uid in ds.users:
        uid = f"U-{ds.next_number('user'):03d}"
    user = User(
        id=uid,
        email=email,
        name=data.name,
        role=Role(data.role),
        password_hash=hash_password(data.password),
        driver_id=data.driver_id if data.role == "driver" else None,
        active=data.active,
        created_at=s.now,
    )
    ds.users[uid] = user
    s.mark("users", user)
    s.audit["entity_id"] = uid
    return user


def update_user(s: Snapshot, user_id: str, data: UserPatch, actor_user_id: str | None) -> User:
    ds = s.dataset
    user = _get(ds.users, user_id, "Benutzer")
    role = data.role or user.role
    driver_id = data.driver_id if data.driver_id is not None else user.driver_id
    _check_role_driver(ds, role, driver_id if role == "driver" else None)
    admins = [u for u in ds.users.values() if u.role == Role.ADMIN and u.active]
    demoting = user.role == Role.ADMIN and (role != Role.ADMIN or data.active is False)
    if demoting and len(admins) <= 1:
        raise TmsError("Mindestens ein aktiver Administrator muss bestehen bleiben", 409)
    if user_id == actor_user_id and data.active is False:
        raise TmsError("Das eigene Konto kann nicht deaktiviert werden", 409)
    if data.name is not None:
        user.name = data.name
    user.role = Role(role)
    user.driver_id = driver_id if role == "driver" else None
    if data.active is not None:
        user.active = data.active
    if data.password:
        user.password_hash = hash_password(data.password)
    s.mark("users", user)
    s.audit["entity_id"] = user.id
    return user


def user_view(u: User) -> dict[str, object]:
    return {
        "id": u.id,
        "email": u.email,
        "name": u.name,
        "role": u.role.value,
        "driver_id": u.driver_id,
        "active": u.active,
        "created_at": u.created_at.isoformat(),
        "last_login": u.last_login.isoformat() if u.last_login else None,
    }


def recent(at: datetime, minutes: float, now: datetime) -> bool:
    return now - at <= timedelta(minutes=minutes)


# --------------------------------------------------------------------------- Nachrichten

MAX_MESSAGES_PER_DRIVER = 200


def running_tour_id(s: Snapshot, driver_id: str) -> str | None:
    """Tour des Fahrers, die jetzt in Ausführung ist (gemeldet oder simuliert)."""
    for t in s.dataset.tours.values():
        if t.driver_id != driver_id or t.status in (TourStatus.DRAFT, TourStatus.CANCELLED):
            continue
        if t.status == TourStatus.IN_PROGRESS or (
            t.planned_start <= s.now and evaluate_tour(t, s.now, s.config).phase == "in_progress"
        ):
            return t.id
    return None


def _running_or_next_tour(s: Snapshot, driver_id: str) -> str | None:
    tours = [
        t
        for t in s.dataset.tours.values()
        if t.driver_id == driver_id
        and (t.status in RELEASED_STATUSES or t.status == TourStatus.IN_PROGRESS)
    ]
    running = [t for t in tours if t.status == TourStatus.IN_PROGRESS]
    pick = running or sorted(tours, key=lambda t: t.planned_start)
    return pick[0].id if pick else None


def send_message(
    s: Snapshot, driver_id: str, sender: str, author: str, text: str, tour_id: str | None = None
) -> Message:
    ds = s.dataset
    _get(ds.drivers, driver_id, "Fahrer")
    text = text.strip()
    if not text:
        raise TmsError("Nachricht ist leer", 422)
    if tour_id is not None:
        tour = _get(ds.tours, tour_id, "Tour")
        if tour.driver_id != driver_id:
            raise TmsError("Tour gehört nicht zu diesem Fahrer", 422)
    msg = Message(
        id=f"M-{ds.next_number('message'):05d}",
        driver_id=driver_id,
        tour_id=tour_id or _running_or_next_tour(s, driver_id),
        sender=sender,
        author=author,
        text=text,
        at=s.now,
    )
    ds.messages[msg.id] = msg
    s.mark("messages", msg)
    thread = sorted(
        (m for m in ds.messages.values() if m.driver_id == driver_id), key=lambda m: m.at
    )
    for old in thread[:-MAX_MESSAGES_PER_DRIVER]:
        del ds.messages[old.id]
        s.mark("messages", None, old.id)
    return msg


def thread(s: Snapshot, driver_id: str) -> list[Message]:
    return sorted(
        (m for m in s.dataset.messages.values() if m.driver_id == driver_id),
        key=lambda m: (m.at, m.id),
    )


def mark_read(s: Snapshot, driver_id: str, reader: str) -> int:
    """Nachrichten an ``reader`` (dispatch | driver) als gelesen markieren."""
    count = 0
    for m in s.dataset.messages.values():
        if m.driver_id == driver_id and m.sender != reader and m.read_at is None:
            m.read_at = s.now
            s.mark("messages", m)
            count += 1
    return count


def message_summary(s: Snapshot) -> list[dict[str, object]]:
    """Je Fahrer: ungelesene Nachrichten an die Disposition und letzte Nachricht."""
    out: dict[str, dict[str, object]] = {}
    for m in sorted(s.dataset.messages.values(), key=lambda m: (m.at, m.id)):
        driver = s.dataset.drivers.get(m.driver_id)
        row = out.setdefault(
            m.driver_id,
            {
                "driver_id": m.driver_id,
                "driver_name": driver.name if driver else m.driver_id,
                "unread": 0,
            },
        )
        if m.sender == "driver" and m.read_at is None:
            row["unread"] = int(row["unread"]) + 1  # type: ignore[call-overload]
        row["last"] = message_view(m)
    return sorted(out.values(), key=lambda r: str(r["last"]["at"]), reverse=True)  # type: ignore[index]


def message_view(m: Message) -> dict[str, object]:
    return {
        "id": m.id,
        "driver_id": m.driver_id,
        "tour_id": m.tour_id,
        "sender": m.sender,
        "author": m.author,
        "text": m.text,
        "at": m.at.isoformat(),
        "read_at": m.read_at.isoformat() if m.read_at else None,
    }


# --------------------------------------------------------------------------- Gerätebindung
#
# Ein Fahrergerät ist höchstens mit einem Fahrer gekoppelt und ein Fahrer höchstens mit
# einem Gerät. Die Kopplung (``Driver.device``) steht mit ihrer Kennung im Sitzungstoken;
# jede Anfrage eines Fahrergeräts wird dagegen geprüft. Beendete Kopplungen werden mit
# Grund vermerkt, damit das betroffene Gerät eine verständliche Meldung erhält.

MAX_REVOCATIONS = 20
REVOCATION_TEXT = {
    "unpaired": "Die Disposition hat dieses Gerät vom Fahrer entkoppelt.",
    "replaced": "Der Fahrer wurde inzwischen mit einem anderen Gerät gekoppelt.",
    "moved": "Dieses Gerät wurde inzwischen mit einem anderen Fahrer gekoppelt.",
    "released": "Das Gerät wurde in der Fahrer-App abgemeldet.",
}


def _revoke(s: Snapshot, driver: Driver, reason: str) -> None:
    if driver.device is None:
        return
    driver.revoked_devices.append(DeviceRevocation(id=driver.device.id, reason=reason, at=s.now))
    del driver.revoked_devices[:-MAX_REVOCATIONS]
    driver.device = None
    s.mark("drivers", driver)


def bind_device(
    s: Snapshot, driver_id: str, device_id: str | None, client: str
) -> tuple[DeviceBinding, list[str]]:
    """Gerät an den Fahrer koppeln (strikt 1:1).

    Ein Gerät, das mit einem anderen Fahrer gekoppelt ist, und ein Fahrer, der mit einem
    anderen Gerät gekoppelt ist, werden abgewiesen, bis die Disposition entkoppelt (bzw. der
    Fahrer sich in der App abmeldet). Dasselbe Gerät darf sich erneut koppeln (z. B. nach
    Ablauf der Sitzung); die bisherige Kopplung endet dann.
    """
    ds = s.dataset
    driver = _get(ds.drivers, driver_id, "Fahrer")
    if device_id:
        other = next(
            (
                d
                for d in ds.drivers.values()
                if d.id != driver_id and d.device and d.device.device_id == device_id
            ),
            None,
        )
        if other is not None:
            raise TmsError(
                f"Dieses Gerät ist bereits mit {other.name} gekoppelt. Die Disposition muss es "
                "zuerst entkoppeln (Fahrer → Gerät entkoppeln).",
                409,
            )
    if driver.device is not None and (not device_id or driver.device.device_id != device_id):
        raise TmsError(
            f"{driver.name} ist bereits mit einem anderen Gerät gekoppelt. Bitte zuerst in der "
            "Disposition entkoppeln.",
            409,
        )
    _revoke(s, driver, "replaced")
    driver.device = DeviceBinding(
        id=secrets.token_urlsafe(12), device_id=device_id, client=client, paired_at=s.now
    )
    s.mark("drivers", driver)
    return driver.device, []


def release_device(s: Snapshot, driver_id: str, binding_id: str) -> None:
    """Abmeldung in der Fahrer-App: eigene Kopplung freigeben."""
    driver = _get(s.dataset.drivers, driver_id, "Fahrer")
    if driver.device is not None and driver.device.id == binding_id:
        _revoke(s, driver, "released")


def unpair_device(s: Snapshot, driver_id: str) -> None:
    driver = _get(s.dataset.drivers, driver_id, "Fahrer")
    if driver.device is None:
        raise TmsError("Mit diesem Fahrer ist kein Gerät gekoppelt", 409)
    _revoke(s, driver, "unpaired")


def device_problem(driver: Driver | None, binding_id: str) -> str | None:
    """Grund, warum die Kopplung ``binding_id`` nicht (mehr) gilt; ``None`` = gültig."""
    if driver is None:
        return "Fahrer nicht mehr vorhanden."
    if driver.device is not None and driver.device.id == binding_id:
        return None
    revoked = next((r for r in driver.revoked_devices if r.id == binding_id), None)
    if revoked is not None:
        return REVOCATION_TEXT.get(revoked.reason, REVOCATION_TEXT["unpaired"])
    if driver.device is not None:
        return REVOCATION_TEXT["replaced"]
    return None  # unbekannt, aber keine andere Kopplung (z. B. neu angelegte Demo-Sandbox)


def adopt_device(s: Snapshot, driver_id: str, binding_id: str, device_id: str | None) -> None:
    """Kopplung aus dem Token übernehmen, wenn der Arbeitsbereich sie nicht kennt
    (Demo-Sandbox nach Neustart oder Tageswechsel neu aufgebaut)."""
    driver = _get(s.dataset.drivers, driver_id, "Fahrer")
    if driver.device is None:
        driver.device = DeviceBinding(id=binding_id, device_id=device_id, paired_at=s.now)
        s.mark("drivers", driver)


def device_user_for_driver(s: Snapshot, driver_id: str) -> User:
    """Aktives Fahrerkonto zum Fahrer; fehlt es, wird ein Gerätekonto ohne bekanntes Passwort
    angelegt (Anmeldung nur über Kopplungscode, bis ein Administrator ein Passwort setzt)."""
    ds = s.dataset
    driver = _get(ds.drivers, driver_id, "Fahrer")
    if not driver.active:
        raise TmsError("Fahrer ist deaktiviert", 409)
    existing = [u for u in ds.users.values() if u.role == Role.DRIVER and u.driver_id == driver_id]
    active = next((u for u in existing if u.active), None)
    if active is not None:
        return active
    if existing:
        raise TmsError("Das Benutzerkonto dieses Fahrers ist deaktiviert", 409)
    uid = f"U-{ds.next_number('user'):03d}"
    while uid in ds.users:
        uid = f"U-{ds.next_number('user'):03d}"
    email = f"{driver_id.lower()}@fahrer.geraet"
    while any(u.email == email for u in ds.users.values()):
        email = f"{driver_id.lower()}-{secrets.token_hex(2)}@fahrer.geraet"
    user = User(
        id=uid,
        email=email,
        name=driver.name,
        role=Role.DRIVER,
        password_hash=hash_password(secrets.token_urlsafe(32)),
        driver_id=driver_id,
        active=True,
        created_at=s.now,
    )
    ds.users[uid] = user
    s.mark("users", user)
    return user
