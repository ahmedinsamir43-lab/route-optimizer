"""Änderungsvorschläge (Neuoptimierung, Ersatzfahrzeug, automatische Tagesplanung).

Vorschläge verändern den Bestand nicht. Wirksam werden sie erst durch die Bestätigung des
Disponenten (``accept``); dabei wird geprüft, ob sich die Tour seit der Berechnung
verändert hat (Revisionsvergleich) und ob der Vorschlag noch aktuell ist (15 min).
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from ..timeplan import LOCAL_TZ
from .commands import (
    TmsError,
    _assign_orders,
    _get,
    _new_tour_number,
    _overlap,
    _plan,
    _store_tour,
    _tour_orders,
    check_resources,
    is_started,
    replan_started,
)
from .demo import local_dt
from .domain import (
    ACTIVE_TOUR_STATUSES,
    Depot,
    DriverStatus,
    Location,
    OrderStatus,
    Proposal,
    StatusChange,
    Tour,
    TourStatus,
    Vehicle,
    VehicleAvailability,
)
from .execution import DONE, evaluate_tour, freeze
from .geo import haversine_km
from .live import TourLive
from .planning import PlanStop, plan_tour
from .runtime import Actor, Snapshot
from .vrp import Resource, solve_vrp

PROPOSAL_TTL = timedelta(minutes=15)
TRANSFER_MINUTES = 30.0
PREPARATION = timedelta(minutes=15)


def _pid() -> str:
    return f"P-{secrets.token_hex(4)}"


def _remaining_km(live: TourLive) -> float:
    return max(0.0, live.tour.distance_km - live.driven_km)


def _outcome(live: TourLive, committed_end: datetime) -> dict[str, object]:
    """Kennzahlen für den Vorher-/Nachher-Vergleich (Verspätung gegen den bisherigen Plan)."""
    open_deliveries = [x for x in live.stops if x.kind == "delivery" and x.state != "done"]
    late = sum(1 for x in open_deliveries if x.window_state == "late")
    end_delay = (
        max(0.0, (live.eta_end - committed_end).total_seconds() / 60) if live.eta_end else None
    )
    return {
        "eta_end": live.eta_end.isoformat() if live.eta_end else None,
        "late_stops": late,
        "delay_minutes": round(end_delay, 1) if end_delay is not None else None,
        "remaining_km": round(_remaining_km(live), 1),
        "cost_eur": live.estimated_cost.total_eur,
        "open_deliveries": len(open_deliveries),
    }


def expire(s: Snapshot) -> None:
    for p in s.dataset.proposals.values():
        if p.status == "pending" and s.now - p.created_at > PROPOSAL_TTL:
            p.status = "stale"
            s.mark("proposals", p)


def _store(s: Snapshot, proposal: Proposal) -> Proposal:
    ds = s.dataset
    # höchstens ein offener Vorschlag je Tour und Art
    for p in ds.proposals.values():
        if (
            p.status == "pending"
            and p.kind == proposal.kind
            and p.tour_id is not None
            and p.tour_id == proposal.tour_id
        ):
            p.status = "stale"
            s.mark("proposals", p)
    ds.proposals[proposal.id] = proposal
    if len(ds.proposals) > 200:
        done = sorted(
            (p for p in ds.proposals.values() if p.status != "pending"), key=lambda p: p.created_at
        )
        for p in done[: len(ds.proposals) - 200]:
            del ds.proposals[p.id]
            s.mark("proposals", None, p.id)
    s.mark("proposals", proposal)
    s.audit["entity_id"] = proposal.id
    return proposal


# --------------------------------------------------------------------- Neuoptimierung


def propose_reoptimize(s: Snapshot, tour_id: str, actor: Actor) -> Proposal:
    ds = s.dataset
    tour = _get(ds.tours, tour_id, "Tour")
    if tour.status not in ACTIVE_TOUR_STATUSES:
        raise TmsError("Tour ist abgeschlossen oder storniert", 409)
    if not is_started(tour, s.now, s.config):
        raise TmsError(
            "Tour ist noch nicht gestartet – Reihenfolge direkt in der Disposition ändern", 409
        )
    new, before_live = replan_started(s, tour, optimize=True)
    after_live = evaluate_tour(new, s.now, s.config)
    before = _outcome(before_live, tour.planned_end)
    after = _outcome(after_live, tour.planned_end)
    after["cost_eur"] = new.planned_cost.total_eur
    after["remaining_km"] = round(max(0.0, new.distance_km - after_live.driven_km), 1)
    changed = [x.order_id for x in new.stops if x.order_id] != [
        x.order_id for x in tour.stops if x.order_id
    ]
    return _store(
        s,
        Proposal(
            id=_pid(),
            kind="reoptimize",
            title=f"Tour {tour.number} neu optimieren",
            created_at=s.now,
            created_by=actor.user,
            tour_id=tour.id,
            base_rev=tour.rev,
            summary={
                "before": before,
                "after": after,
                "sequence_changed": changed,
                "note": "Erledigte Stopps bleiben unverändert; Restplan ab aktueller Position.",
            },
            tours=[new],
        ),
    )


# --------------------------------------------------------------------- Ersatzfahrzeug


def _free_resources(
    s: Snapshot, depot: Depot, start: datetime, end: datetime, exclude_vehicle: str | None
) -> tuple[list[Vehicle], list]:  # type: ignore[type-arg]
    ds = s.dataset
    day = start.astimezone(LOCAL_TZ).date()
    vehicles = [
        v
        for v in ds.vehicles.values()
        if v.active
        and v.id != exclude_vehicle
        and v.availability not in (VehicleAvailability.MAINTENANCE, VehicleAvailability.BREAKDOWN)
        and _overlap(ds, "vehicle_id", v.id, start, end, None) is None
    ]
    drivers = [
        d
        for d in ds.drivers.values()
        if d.active
        and d.status != DriverStatus.UNAVAILABLE
        and d.absence_on(day) is None
        and _overlap(ds, "driver_id", d.id, start, end, None) is None
    ]

    def dist(v: Vehicle) -> float:
        loc = ds.depots[v.depot_id].location
        return haversine_km(loc.lat, loc.lng, depot.location.lat, depot.location.lng)

    vehicles.sort(key=lambda v: (v.depot_id != depot.id, dist(v), v.type.fixed_cost_per_day_eur))
    return vehicles, drivers


def propose_replacement(
    s: Snapshot, tour_id: str, actor: Actor, vehicle_id: str | None, driver_id: str | None
) -> Proposal:
    ds = s.dataset
    cfg, now = s.config, s.now
    tour = _get(ds.tours, tour_id, "Tour")
    old = tour.model_copy(deep=True)
    if old.execution.mode == "simulated":
        live, _ = freeze(old, now, cfg)
    else:
        live = evaluate_tour(old, now, cfg)
    if live.phase != "aborted" and old.execution.aborted_at is None:
        raise TmsError("Ersatzfahrzeug nur bei unterbrochenen Touren (Ausfall)", 409)
    open_stops = [x for x in old.stops if x.kind == "delivery" and x.exec_status not in DONE]
    if not open_stops:
        raise TmsError("Keine offenen Zustellungen", 409)
    orders = [ds.orders[x.order_id] for x in open_stops if x.order_id in ds.orders]
    pallets = sum(o.pallets for o in orders)
    weight = sum(o.weight_kg for o in orders)
    origin = ds.depots[old.depot_id]
    start = now + PREPARATION
    horizon = start + timedelta(hours=8)
    vehicles, drivers = _free_resources(s, origin, start, horizon, old.vehicle_id)
    if vehicle_id:
        vehicle = _get(ds.vehicles, vehicle_id, "Fahrzeug")
        if vehicle not in vehicles:
            raise TmsError(f"Fahrzeug {vehicle.plate} ist nicht verfügbar", 409)
    else:
        fitting = [v for v in vehicles if v.type.pallets >= pallets and v.type.payload_kg >= weight]
        if not fitting:
            raise TmsError("Kein freies Fahrzeug mit ausreichender Kapazität verfügbar", 409)
        vehicle = fitting[0]
    if driver_id:
        driver = _get(ds.drivers, driver_id, "Fahrer")
        if driver not in drivers:
            raise TmsError(f"{driver.name} ist nicht verfügbar", 409)
    else:
        licensed = [d for d in drivers if vehicle.type.license_class in d.license_classes]
        licensed.sort(key=lambda d: (d.id != vehicle.driver_id, d.depot_id != vehicle.depot_id))
        if not licensed:
            raise TmsError(f"Kein freier Fahrer für {vehicle.plate} verfügbar", 409)
        driver = licensed[0]
    depot = ds.depots[vehicle.depot_id]
    transfer = Location(
        name=f"Übernahme von {old.number}",
        address="Standort des ausgefallenen Fahrzeugs",
        city="",
        lat=live.position[0],
        lng=live.position[1],
    )
    # 1) Reihenfolge der offenen Zustellungen ab dem Übernahmeort optimieren
    inner = [PlanStop(transfer, TRANSFER_MINUTES, "transfer")]
    inner += [
        PlanStop(x.location, x.service_minutes, "delivery", x.order_id, x.window)
        for x in open_stops
    ]
    inner.append(PlanStop(depot.location, 0.0, "depot_end"))
    first = plan_tour(
        inner, vehicle.type, start, cfg, use_windows=True, max_shift_minutes=None, time_limit_s=1.0
    )
    ordered = [inner[k] for k in first.order]
    # 2) Gesamttour Depot -> Übernahme -> Zustellungen -> Depot mit fester Reihenfolge
    points = [PlanStop(depot.location, 15.0, "depot_start"), *ordered]
    plan = plan_tour(
        points, vehicle.type, start, cfg, keep_order=True, use_windows=True, max_shift_minutes=None
    )
    warnings = check_resources(
        s,
        tour_id=None,
        depot=depot,
        vehicle=vehicle,
        driver=driver,
        start=start,
        end=plan.stops[-1].planned_departure,
        orders=orders,
        check_past=False,
    )
    number = f"{old.number}-E"
    new = plan.to_tour(
        number,
        number,
        TourStatus.ASSIGNED,
        depot.id,
        driver.id,
        vehicle.id,
        orders,
        simulated=old.simulated,
    )
    new.history = [
        StatusChange(at=now, status=TourStatus.ASSIGNED, note=f"Ersatztour für {old.number}")
    ]
    new.notes = f"Ersatztour für {old.number} (Fahrzeugausfall)"
    for x in old.stops:
        if x.exec_status not in DONE:
            x.exec_status = "transferred"
            x.exec_note = f"übergeben an {number}"
    old.status = TourStatus.ABORTED
    old.execution.aborted_at = old.execution.aborted_at or now
    old.execution.abort_reason = old.execution.abort_reason or "breakdown"
    old.execution.mode = "reported"
    old.execution.started_at = old.execution.started_at or old.planned_start
    old.execution.resume = None
    old.rev = tour.rev + 1
    old.history.append(
        StatusChange(at=now, status=TourStatus.ABORTED, note=f"Restaufträge an {number} übergeben")
    )
    after = evaluate_tour(new, now, cfg)
    return _store(
        s,
        Proposal(
            id=_pid(),
            kind="replacement",
            title=f"Ersatzfahrzeug für Tour {tour.number}",
            created_at=now,
            created_by=actor.user,
            tour_id=tour.id,
            base_rev=tour.rev,
            summary={
                "vehicle": {"id": vehicle.id, "plate": vehicle.plate, "type": vehicle.type.label},
                "driver": {"id": driver.id, "name": driver.name},
                "depot": depot.name,
                "orders": [o.number for o in orders],
                "start": start.isoformat(),
                "eta_end": new.planned_end.isoformat(),
                "late_stops": sum(1 for x in after.stops if x.window_state == "late"),
                "distance_km": new.distance_km,
                "cost_eur": new.planned_cost.total_eur,
                "warnings": warnings + plan.notes,
                "note": "Übernahme am Standort des ausgefallenen Fahrzeugs (30 min Umladen).",
            },
            tours=[new, old],
        ),
    )


# --------------------------------------------------------------------- Tagesplanung (VRP)


def propose_auto_plan(
    s: Snapshot,
    day_value,
    depot_id: str,
    order_ids: list[str] | None,
    actor: Actor,  # noqa: ANN001
) -> Proposal:
    ds = s.dataset
    cfg, now = s.config, s.now
    depot = _get(ds.depots, depot_id, "Depot")
    candidates = [
        o
        for o in ds.orders.values()
        if o.status == OrderStatus.OPEN
        and o.tour_id is None
        and (o.depot_id or depot.id) == depot.id
        and o.delivery_window.start.astimezone(LOCAL_TZ).date() == day_value
        and (order_ids is None or o.id in order_ids)
    ]
    if not candidates:
        raise TmsError("Keine offenen Aufträge für diesen Tag und dieses Depot", 422)
    opening = local_dt(day_value, depot.opening_from)
    closing = local_dt(day_value, depot.opening_to)
    earliest_global = max(opening, now + timedelta(minutes=30))
    if earliest_global >= closing:
        raise TmsError("Depot ist für diesen Tag bereits geschlossen", 422)
    resources: list[Resource] = []
    used_drivers: set[str] = set()
    vehicles = sorted(
        (v for v in ds.vehicles.values() if v.depot_id == depot.id and v.active),
        key=lambda v: v.id,
    )
    for v in vehicles:
        if v.availability in (VehicleAvailability.MAINTENANCE, VehicleAvailability.BREAKDOWN):
            continue
        free_from = earliest_global
        for t in ds.tours.values():
            if (
                t.vehicle_id == v.id
                and t.status in ACTIVE_TOUR_STATUSES
                and t.service_date == day_value
            ):
                free_from = max(free_from, t.planned_end + timedelta(minutes=15))
        if free_from >= closing - timedelta(hours=1):
            continue
        pool = [ds.drivers[v.driver_id]] if v.driver_id in ds.drivers else []
        pool += sorted(
            (d for d in ds.drivers.values() if d.depot_id == depot.id and d.id != v.driver_id),
            key=lambda d: (d.vehicle_id is not None, d.id),
        )
        for d in pool:
            if (
                d.id in used_drivers
                or not d.active
                or d.status == DriverStatus.UNAVAILABLE
                or d.absence_on(day_value) is not None
                or v.type.license_class not in d.license_classes
            ):
                continue
            busy_until = free_from
            for t in ds.tours.values():
                if (
                    t.driver_id == d.id
                    and t.status in ACTIVE_TOUR_STATUSES
                    and t.service_date == day_value
                ):
                    busy_until = max(busy_until, t.planned_end + timedelta(minutes=15))
            shift_end = local_dt(day_value, d.shift_end)
            latest = min(closing, shift_end) - timedelta(hours=1)
            earliest = max(busy_until, local_dt(day_value, d.shift_start))
            if earliest >= latest:
                continue
            resources.append(Resource(v, d, earliest, latest))
            used_drivers.add(d.id)
            break
    origin = local_dt(day_value, "00:00")
    result = solve_vrp(depot, candidates, resources, origin, cfg)
    tours: list[Tour] = []
    for k, (res, seq, departure) in enumerate(result.routes, start=1):
        plan = _plan(s, depot, res.vehicle, seq, departure, optimize=True)
        temp = f"VORSCHLAG-{k}"
        tour = plan.to_tour(
            temp,
            temp,
            TourStatus.DRAFT,
            depot.id,
            res.driver.id,
            res.vehicle.id,
            seq,
            simulated=ds.simulated,
        )
        tours.append(tour)
    unassigned = [
        {"order_id": o.id, "number": o.number, "reason": reason} for o, reason in result.dropped
    ]
    return _store(
        s,
        Proposal(
            id=_pid(),
            kind="auto_plan",
            title=f"Tagesplanung {depot.name}, {day_value:%d.%m.%Y}",
            created_at=now,
            created_by=actor.user,
            summary={
                "day": day_value.isoformat(),
                "depot_id": depot.id,
                "orders": len(candidates),
                "planned": sum(len([x for x in t.stops if x.order_id]) for t in tours),
                "tours": len(tours),
                "resources": len(resources),
                "distance_km": round(sum(t.distance_km for t in tours), 1),
                "cost_eur": round(sum(t.planned_cost.total_eur for t in tours), 2),
                "revenue_eur": round(sum(t.revenue_eur for t in tours), 2),
                "window_violations": sum(t.window_violations_planned for t in tours),
                "method": "OR-Tools VRP (Kapazität, Zeitfenster, heterogene Flotte), "
                "Reihenfolge je Tour mit dem bestehenden Routenoptimierer",
            },
            tours=tours,
            unassigned=unassigned,
        ),
    )


# --------------------------------------------------------------------- Entscheidung


def _pending(s: Snapshot, proposal_id: str) -> Proposal:
    expire(s)
    proposal = _get(s.dataset.proposals, proposal_id, "Vorschlag")
    if proposal.status == "stale":
        raise TmsError("Vorschlag ist veraltet – bitte neu berechnen", 409)
    if proposal.status != "pending":
        raise TmsError("Vorschlag wurde bereits entschieden", 409)
    return proposal


def _check_base(s: Snapshot, proposal: Proposal) -> Tour:
    tour = _get(s.dataset.tours, proposal.tour_id, "Tour")
    if tour.rev != proposal.base_rev:
        proposal.status = "stale"
        s.mark("proposals", proposal)
        raise TmsError("Tour wurde zwischenzeitlich geändert – Vorschlag ist veraltet", 409)
    return tour


def accept(s: Snapshot, proposal_id: str, actor: Actor) -> Proposal:
    ds = s.dataset
    proposal = _pending(s, proposal_id)
    if proposal.kind == "reoptimize":
        tour = _check_base(s, proposal)
        new = proposal.tours[0].model_copy(deep=True)
        new.rev = tour.rev + 1
        new.history.append(
            StatusChange(at=s.now, status="accepted", note=f"bestätigt von {actor.user}")
        )
        _store_tour(s, new)
    elif proposal.kind == "replacement":
        _check_base(s, proposal)
        new, old = (t.model_copy(deep=True) for t in proposal.tours)
        if new.id in ds.tours:
            raise TmsError("Ersatztour existiert bereits", 409)
        for attr in ("vehicle_id", "driver_id"):
            clash = _overlap(
                ds, attr, getattr(new, attr), new.planned_start, new.planned_end, old.id
            )
            if clash is not None:
                proposal.status = "stale"
                s.mark("proposals", proposal)
                raise TmsError(f"Ressource inzwischen in Tour {clash.number} eingeplant", 409)
        for o in _tour_orders(ds, new):
            o.tour_id = new.id
            o.driver_id = new.driver_id
            o.history.append(
                StatusChange(at=s.now, status=o.status, note=f"umgeladen auf {new.number}")
            )
            s.mark("orders", o)
        broken = ds.vehicles.get(old.vehicle_id or "")
        if broken is not None:
            broken.availability = VehicleAvailability.BREAKDOWN
            broken.maintenance_status = "Ausfall – Werkstatt"
            s.mark("vehicles", broken)
        spare = ds.vehicles[new.vehicle_id or ""]
        spare.availability = VehicleAvailability.IN_USE
        s.mark("vehicles", spare)
        _store_tour(s, old)
        _store_tour(s, new)
    elif proposal.kind == "auto_plan":
        created = []
        for t in proposal.tours:
            orders = [ds.orders.get(x.order_id or "") for x in t.stops if x.order_id]
            if any(o is None or o.status != OrderStatus.OPEN or o.tour_id for o in orders):
                proposal.status = "stale"
                s.mark("proposals", proposal)
                raise TmsError(
                    "Aufträge wurden zwischenzeitlich disponiert – Vorschlag veraltet", 409
                )
            check_resources(
                s,
                tour_id=None,
                depot=ds.depots[t.depot_id],
                vehicle=ds.vehicles[t.vehicle_id or ""],
                driver=ds.drivers[t.driver_id or ""],
                start=t.planned_start,
                end=t.planned_end,
                orders=[o for o in orders if o is not None],
            )
        for t in proposal.tours:
            orders = [ds.orders[x.order_id] for x in t.stops if x.order_id]
            tour = t.model_copy(deep=True)
            number = _new_tour_number(ds, ds.depots[t.depot_id], t.service_date)
            tour.id = tour.number = number
            tour.history = [
                StatusChange(at=s.now, status=TourStatus.DRAFT, note="automatische Tagesplanung")
            ]
            tour.optimizer = "OR-Tools VRP + bestehender Routenoptimierer"
            _assign_orders(s, tour, orders, OrderStatus.PLANNED)
            _store_tour(s, tour)
            created.append(number)
        proposal.summary = {**proposal.summary, "created": created}
    proposal.status = "accepted"
    proposal.decided_at = s.now
    proposal.decided_by = actor.user
    s.mark("proposals", proposal)
    s.audit["entity_id"] = proposal.id
    s.audit["detail"] = proposal.title
    return proposal


def reject(s: Snapshot, proposal_id: str, actor: Actor) -> Proposal:
    proposal = _pending(s, proposal_id)
    proposal.status = "rejected"
    proposal.decided_at = s.now
    proposal.decided_by = actor.user
    s.mark("proposals", proposal)
    s.audit["entity_id"] = proposal.id
    s.audit["detail"] = proposal.title
    return proposal
