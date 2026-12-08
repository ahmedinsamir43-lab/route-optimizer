"""Abbildung von Domänenobjekten und Ist-Zuständen auf API-Antworten (Darstellungsschicht)."""

from __future__ import annotations

from datetime import datetime

from . import duty
from .analytics import utilization
from .dataset import Dataset
from .devices import DeviceRegistry
from .domain import DriverStatus, LiveState, OrderStatus, Tour, TourStatus, VehicleAvailability
from .geo import nearest
from .live import Forecast, StopState, TourLive
from .reference_data import all_places

_PLACES = all_places()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _pt(p: tuple[float, float]) -> dict[str, float]:
    return {"lat": round(p[0], 5), "lng": round(p[1], 5)}


def tour_status(live: TourLive) -> str:
    if live.phase == "planned":
        return live.tour.status.value
    return live.phase


def forecast_view(fc: Forecast | None) -> dict[str, object] | None:
    """Prognose der laufenden Tour: Mehrstrecke, Mehrkosten, Tagesgrenzen."""
    if fc is None:
        return None
    return {
        "source": fc.source,
        "extra_km": fc.extra_km,
        "extra_drive_minutes": fc.extra_drive_minutes,
        "end_delay_minutes": fc.end_delay_minutes,
        "planned_work_minutes": fc.planned_work_minutes,
        "work_minutes": fc.work_minutes,
        "extra_work_minutes": fc.extra_work_minutes,
        "drive_minutes": fc.drive_minutes,
        "shift_minutes": fc.shift_minutes,
        "break_minutes": fc.break_minutes,
        "state": fc.state,
        "checks": [
            {
                "key": c.key,
                "label": c.label,
                "minutes": c.minutes,
                "limit": c.limit,
                "warn": c.warn,
                "state": c.state,
                "basis": c.basis,
            }
            for c in fc.checks
        ],
        "breaks": [{"start": _iso(at), "minutes": round(m, 1)} for at, m in fc.breaks],
        "path": [_pt(p) for p in fc.path],
        "extra_cost": fc.extra_cost.model_dump() if fc.extra_cost else None,
    }


def stop_view(s: StopState, ds: Dataset) -> dict[str, object]:
    order = ds.orders.get(s.order_id or "")
    customer = ds.customers.get(order.customer_id) if order else None
    notified = [h.at for h in order.history if h.status == "notified"] if order else []
    return {
        "sequence": s.sequence,
        "kind": s.kind,
        "order_id": s.order_id,
        "order_number": order.number if order else None,
        "customer": customer.name if customer else None,
        "name": s.name,
        "address": order.delivery.address if order else None,
        "city": s.city,
        "lat": round(s.lat, 5),
        "lng": round(s.lng, 5),
        "planned_arrival": _iso(s.planned_arrival),
        "arrival": _iso(s.arrival),
        "departure": _iso(s.departure),
        "window_start": _iso(s.window_start),
        "window_end": _iso(s.window_end),
        "state": s.state,
        "delay_minutes": s.delay_minutes,
        "window_state": s.window_state,
        "contact": (
            {
                "name": customer.contact_name,
                "phone": customer.phone,
                "email": customer.email,
            }
            if customer
            else None
        ),
        "notified_at": _iso(max(notified)) if notified else None,
    }


def tour_row(live: TourLive, ds: Dataset) -> dict[str, object]:
    t = live.tour
    driver = ds.drivers.get(t.driver_id or "")
    vehicle = ds.vehicles.get(t.vehicle_id or "")
    depot = ds.depots[t.depot_id]
    deliveries = [s for s in live.stops if s.kind == "delivery"]
    next_stop = live.stops[live.next_stop] if live.next_stop is not None else None
    stops = [stop_view(s, ds) for s in live.stops]
    for view, stop in zip(stops, t.stops, strict=True):
        view["address"] = stop.location.address
        view["service_minutes"] = stop.service_minutes
    return {
        "id": t.id,
        "number": t.number,
        "version": t.version,
        "status": tour_status(live),
        "state": live.state.value,
        "depot": {"id": depot.id, "name": depot.name, "city": depot.location.city},
        "driver": {"id": driver.id, "name": driver.name} if driver else None,
        "vehicle": (
            {"id": vehicle.id, "plate": vehicle.plate, "type": vehicle.type.label}
            if vehicle
            else None
        ),
        "start": {"city": t.stops[0].location.city, "name": t.stops[0].location.name},
        "end": {"city": t.stops[-1].location.city, "name": t.stops[-1].location.name},
        "planned_start": _iso(t.planned_start),
        "planned_end": _iso(t.planned_end),
        "eta_end": _iso(live.eta_end),
        "progress": live.progress,
        "distance_km": t.distance_km,
        "driven_km": live.driven_km,
        "drive_minutes": t.drive_minutes,
        "planned_cost": t.planned_cost.total_eur,
        "estimated_cost": live.estimated_cost.total_eur,
        "cost_breakdown": live.estimated_cost.model_dump(),
        "revenue": t.revenue_eur,
        "utilization": round(utilization(t, ds), 1),
        "remaining_drive_day_minutes": live.remaining_drive_day_minutes,
        "remaining_drive_block_minutes": live.remaining_drive_block_minutes,
        "delay_minutes": live.delay_minutes,
        "window_status": live.window_status,
        "window_violations": live.window_violations,
        "stops_total": len(deliveries),
        "stops_done": sum(1 for s in deliveries if s.state == "done"),
        "next_stop": (
            {"city": next_stop.city, "name": next_stop.name, "eta": _iso(next_stop.arrival)}
            if next_stop
            else None
        ),
        "activity": live.activity,
        "position": _pt(live.position),
        "last_update": _iso(live.last_update),
        "gps_ok": live.gps_ok,
        "events": live.events,
        "planned_path": [_pt(p) for p in live.planned_path],
        "traveled_path": [_pt(p) for p in live.traveled_path],
        "stops": stops,
        "reference_distance_km": t.reference_distance_km,
        "reference_cost": t.reference_cost.total_eur,
        "simulated": t.simulated,
        "rev": t.rev,
        "execution_mode": t.execution.mode,
        "stored_status": t.status.value,
        "started": live.phase != "planned",
        "notes": t.notes,
        "load_pallets": t.load_pallets,
        "load_weight_kg": t.load_weight_kg,
        "window_violations_planned": t.window_violations_planned,
        "position_source": live.position_source,
        "off_route_km": live.off_route_km,
        "resume_at": _iso(live.resume_at),
        "service_date": t.service_date.isoformat(),
        "forecast": forecast_view(live.forecast),
    }


def tour_detail(live: TourLive, ds: Dataset) -> dict[str, object]:
    t: Tour = live.tour
    row = tour_row(live, ds)
    row.update(
        {
            "planned_cost_breakdown": t.planned_cost.model_dump(),
            "reference_cost_breakdown": t.reference_cost.model_dump(),
            "reference_drive_minutes": t.reference_drive_minutes,
            "service_minutes": t.service_minutes,
            "load": {
                "weight_kg": t.load_weight_kg,
                "pallets": t.load_pallets,
                "volume_m3": t.load_volume_m3,
            },
            "breaks": [
                {"after_sequence": b.after_sequence, "start": _iso(b.start), "minutes": b.minutes}
                for b in t.breaks
            ],
            "driven_minutes": live.driven_minutes,
            "optimizer": t.optimizer,
            "optimization_mode": t.optimization_mode,
            "history": [h.model_dump(mode="json") for h in t.history],
            "scenario": t.scenario.kind,
        }
    )
    return row


def _current(lives: list[TourLive], now: datetime) -> TourLive | None:
    """Maßgebliche Tour einer Ressource am Tag: laufend > nächste geplante > letzte beendete."""
    if not lives:
        return None
    running = [lv for lv in lives if lv.phase in ("in_progress", "aborted")]
    if running:
        return running[0]
    planned = sorted(
        (lv for lv in lives if lv.phase == "planned" and lv.tour.status != TourStatus.CANCELLED),
        key=lambda lv: lv.tour.planned_start,
    )
    if planned:
        return planned[0]
    done = sorted(
        (lv for lv in lives if lv.phase == "completed"), key=lambda lv: lv.tour.planned_end
    )
    return done[-1] if done else None


def _group(lives: dict[str, TourLive], attr: str) -> dict[str, list[TourLive]]:
    out: dict[str, list[TourLive]] = {}
    for lv in lives.values():
        key = getattr(lv.tour, attr)
        if key and lv.tour.status not in (TourStatus.CANCELLED, TourStatus.DRAFT):
            out.setdefault(key, []).append(lv)
    return out


def driver_rows(
    ds: Dataset,
    lives: dict[str, TourLive],
    now: datetime | None = None,
    devices: DeviceRegistry | None = None,
) -> list[dict[str, object]]:
    grouped = _group(lives, "driver_id")
    unread: dict[str, int] = {}
    for m in ds.messages.values():
        if m.sender == "driver" and m.read_at is None:
            unread[m.driver_id] = unread.get(m.driver_id, 0) + 1
    rows = []
    for d in ds.drivers.values():
        tours_today = grouped.get(d.id, [])
        lv = _current(tours_today, now or ds.generated_at)
        status = d.status
        absence = d.absence_on(ds.day)
        absence_reason = absence.reason if absence else d.absence_reason
        if absence is not None:
            status = DriverStatus.UNAVAILABLE
        connection = "none"
        position = None
        place = None
        if lv is not None:
            if lv.phase in ("in_progress", "aborted"):
                status = lv.driver_status
                connection = "online" if lv.gps_ok else "offline"
                position = _pt(lv.position)
                place = nearest(lv.position[0], lv.position[1], _PLACES)[0]
            elif lv.phase == "completed":
                status = DriverStatus.AVAILABLE
                position = _pt(lv.position)
                place = nearest(lv.position[0], lv.position[1], _PLACES)[0]
        driven = sum(x.driven_minutes for x in tours_today)
        remaining_day = round(max(0.0, 540.0 - driven), 1)
        remaining_block = (
            lv.remaining_drive_block_minutes if lv and lv.phase != "planned" else 270.0
        )
        drive_source = "estimated"
        duty_violations: list[str] = []
        if d.duty_log:
            # Tätigkeitsprotokoll der Fahrer-App vorhanden: Werte daraus statt Schätzung
            ev = duty.evaluate(d.duty_log, now or ds.generated_at)
            checks = {c["key"]: c for c in ev["checks"]}
            remaining_day = checks["drive_day"]["remaining_minutes"]
            remaining_block = checks["drive_block"]["remaining_minutes"]
            driven = checks["drive_day"]["value_minutes"]
            drive_source = "protocol"
            duty_violations = list(ev["violations"])
        rows.append(
            {
                "id": d.id,
                "name": d.name,
                "device": devices.view(d.id) if devices is not None else None,
                "unread_messages": unread.get(d.id, 0),
                "device_binding": (
                    {"paired_at": d.device.paired_at.isoformat(), "client": d.device.client}
                    if d.device is not None
                    else None
                ),
                "phone": d.phone,
                "email": d.email,
                "depot_id": d.depot_id,
                "status": status.value,
                "absence_reason": absence_reason,
                "absences": [a.model_dump(mode="json") for a in d.absences],
                "license_classes": d.license_classes,
                "shift_start": d.shift_start,
                "shift_end": d.shift_end,
                "vehicle_id": d.vehicle_id,
                "active": d.active,
                "notes": d.notes,
                "tours_today": [
                    {
                        "id": x.tour.id,
                        "number": x.tour.number,
                        "phase": x.phase,
                        "start": _iso(x.tour.planned_start),
                        "end": _iso(x.tour.planned_end),
                    }
                    for x in sorted(tours_today, key=lambda x: x.tour.planned_start)
                ],
                "tour_id": lv.tour.id if lv else None,
                "tour_number": lv.tour.number if lv else None,
                "tour_phase": lv.phase if lv else None,
                "state": lv.state.value if lv else None,
                "progress": lv.progress if lv else None,
                "eta_end": _iso(lv.eta_end) if lv else None,
                "planned_end": _iso(lv.tour.planned_end) if lv else None,
                "delay_minutes": lv.delay_minutes if lv else None,
                "end_delay_minutes": (
                    lv.forecast.end_delay_minutes if lv and lv.forecast else None
                ),
                "duty_forecast": (
                    {
                        "state": lv.forecast.state,
                        "work_minutes": lv.forecast.work_minutes,
                        "drive_minutes": lv.forecast.drive_minutes,
                        "shift_minutes": lv.forecast.shift_minutes,
                        "exceeded": [c.label for c in lv.forecast.checks if c.state != "ok"],
                    }
                    if lv and lv.forecast
                    else None
                ),
                "position": position,
                "place": place,
                "last_update": _iso(lv.last_update) if lv else None,
                "connection": connection,
                "remaining_drive_day_minutes": remaining_day,
                "remaining_drive_block_minutes": remaining_block,
                "driven_minutes": round(driven, 1),
                "drive_time_source": drive_source,
                "duty_violations": duty_violations,
                "completed_tours_30d": d.completed_tours_30d,
                "simulated": ds.simulated,
            }
        )
    return rows


def vehicle_rows(
    ds: Dataset, lives: dict[str, TourLive], now: datetime | None = None
) -> list[dict[str, object]]:
    grouped = _group(lives, "vehicle_id")
    rows = []
    for v in ds.vehicles.values():
        lv = _current(grouped.get(v.id, []), now or ds.generated_at)
        depot = ds.depots[v.depot_id].location if v.depot_id in ds.depots else None
        availability = v.availability
        state = "idle"
        position = {"lat": depot.lat, "lng": depot.lng} if depot else None
        if lv is not None:
            state = lv.state.value
            if lv.phase != "planned":
                position = _pt(lv.position)
            if lv.phase == "aborted" and lv.tour.execution.abort_reason == "breakdown":
                availability = VehicleAvailability.BREAKDOWN
            elif lv.phase == "in_progress":
                availability = VehicleAvailability.IN_USE
            elif lv.phase == "completed" and availability == VehicleAvailability.IN_USE:
                availability = VehicleAvailability.AVAILABLE
        elif availability in (VehicleAvailability.MAINTENANCE, VehicleAvailability.BREAKDOWN):
            state = LiveState.NO_SIGNAL.value
        elif availability == VehicleAvailability.IN_USE:
            availability = VehicleAvailability.AVAILABLE
        rows.append(
            {
                "id": v.id,
                "plate": v.plate,
                "type": v.type.label,
                "type_code": v.type.code,
                "depot_id": v.depot_id,
                "availability": availability.value,
                "stored_availability": v.availability.value,
                "state": state,
                "position": position,
                "driver_id": v.driver_id,
                "tour_id": lv.tour.id if lv else None,
                "tour_number": lv.tour.number if lv else None,
                "last_update": _iso(lv.last_update) if lv else None,
                "odometer_km": v.odometer_km,
                "maintenance_status": v.maintenance_status,
                "maintenance_due_km": v.maintenance_due_km,
                "maintenance_due_date": v.maintenance_due_date.isoformat()
                if v.maintenance_due_date
                else None,
                "maintenance_log": [m.model_dump(mode="json") for m in v.maintenance_log],
                "payload_kg": v.type.payload_kg,
                "pallets": v.type.pallets,
                "volume_m3": v.type.volume_m3,
                "license_class": v.type.license_class,
                "telematics": v.telematics,
                "active": v.active,
                "notes": v.notes,
            }
        )
    return rows


def order_rows(ds: Dataset, status: dict[str, OrderStatus]) -> list[dict[str, object]]:
    rows = []
    for o in ds.orders.values():
        customer = ds.customers.get(o.customer_id)
        tour = ds.tours.get(o.tour_id or "")
        rows.append(
            {
                "id": o.id,
                "number": o.number,
                "customer_id": o.customer_id,
                "customer": customer.name if customer else o.customer_id,
                "depot_id": o.depot_id,
                "pickup_city": o.pickup.city,
                "delivery": o.delivery.model_dump(),
                "delivery_city": o.delivery.city,
                "delivery_address": o.delivery.address,
                "delivery_window_start": _iso(o.delivery_window.start),
                "delivery_window_end": _iso(o.delivery_window.end),
                "priority": o.priority.value,
                "weight_kg": o.weight_kg,
                "volume_m3": o.volume_m3,
                "pallets": o.pallets,
                "loading_minutes": o.loading_minutes,
                "unloading_minutes": o.unloading_minutes,
                "requirements": o.requirements,
                "notes": o.notes,
                "reference": o.reference,
                "price_eur": o.price_eur,
                "status": status.get(o.id, o.status).value,
                "planning_status": o.status.value,
                "tour_id": o.tour_id,
                "tour_number": tour.number if tour else None,
                "driver_id": o.driver_id,
                "created_at": _iso(o.created_at),
                "history": [h.model_dump(mode="json") for h in o.history],
            }
        )
    rows.sort(key=lambda r: (str(r["delivery_window_start"]), str(r["number"])))
    return rows


def customer_rows(ds: Dataset) -> list[dict[str, object]]:
    counts: dict[str, int] = {}
    for o in ds.orders.values():
        counts[o.customer_id] = counts.get(o.customer_id, 0) + 1
    return [
        {**c.model_dump(mode="json"), "open_orders": counts.get(c.id, 0)}
        for c in sorted(ds.customers.values(), key=lambda c: c.name)
    ]
