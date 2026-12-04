"""Abbildung von Domänenobjekten und Ist-Zuständen auf API-Antworten (Darstellungsschicht)."""

from __future__ import annotations

from datetime import datetime

from .analytics import utilization
from .demo import Dataset
from .domain import DriverStatus, LiveState, OrderStatus, Tour, VehicleAvailability
from .geo import nearest
from .live import StopState, TourLive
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


def stop_view(s: StopState, ds: Dataset) -> dict[str, object]:
    order = ds.orders.get(s.order_id or "")
    customer = ds.customers.get(order.customer_id) if order else None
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


def driver_rows(ds: Dataset, lives: dict[str, TourLive]) -> list[dict[str, object]]:
    by_driver = {lv.tour.driver_id: lv for lv in lives.values()}
    rows = []
    for d in ds.drivers.values():
        lv = by_driver.get(d.id)
        status = d.status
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
        rows.append(
            {
                "id": d.id,
                "name": d.name,
                "depot_id": d.depot_id,
                "status": status.value,
                "absence_reason": d.absence_reason,
                "license_classes": d.license_classes,
                "vehicle_id": d.vehicle_id,
                "tour_id": lv.tour.id if lv else None,
                "tour_number": lv.tour.number if lv else None,
                "tour_phase": lv.phase if lv else None,
                "state": lv.state.value if lv else None,
                "progress": lv.progress if lv else None,
                "eta_end": _iso(lv.eta_end) if lv else None,
                "position": position,
                "place": place,
                "last_update": _iso(lv.last_update) if lv else None,
                "connection": connection,
                "remaining_drive_day_minutes": (lv.remaining_drive_day_minutes if lv else 540.0),
                "remaining_drive_block_minutes": (
                    lv.remaining_drive_block_minutes if lv else 270.0
                ),
                "driven_minutes": lv.driven_minutes if lv else 0.0,
                "drive_time_source": "estimated",
                "completed_tours_30d": d.completed_tours_30d,
                "simulated": True,
            }
        )
    return rows


def vehicle_rows(ds: Dataset, lives: dict[str, TourLive]) -> list[dict[str, object]]:
    by_vehicle = {lv.tour.vehicle_id: lv for lv in lives.values()}
    rows = []
    for v in ds.vehicles.values():
        lv = by_vehicle.get(v.id)
        depot = ds.depots[v.depot_id].location
        availability = v.availability
        state = "idle"
        position = {"lat": depot.lat, "lng": depot.lng}
        if lv is not None:
            state = lv.state.value
            if lv.phase != "planned":
                position = _pt(lv.position)
            if lv.phase == "aborted":
                availability = VehicleAvailability.BREAKDOWN
            elif lv.phase == "completed":
                availability = VehicleAvailability.AVAILABLE
        elif availability == VehicleAvailability.MAINTENANCE:
            state = LiveState.NO_SIGNAL.value
        rows.append(
            {
                "id": v.id,
                "plate": v.plate,
                "type": v.type.label,
                "type_code": v.type.code,
                "depot_id": v.depot_id,
                "availability": availability.value,
                "state": state,
                "position": position,
                "driver_id": v.driver_id,
                "tour_id": lv.tour.id if lv else None,
                "last_update": _iso(lv.last_update) if lv else None,
                "odometer_km": v.odometer_km,
                "maintenance_status": v.maintenance_status,
                "payload_kg": v.type.payload_kg,
                "pallets": v.type.pallets,
                "volume_m3": v.type.volume_m3,
                "telematics": v.telematics,
            }
        )
    return rows


def order_rows(ds: Dataset, status: dict[str, OrderStatus]) -> list[dict[str, object]]:
    rows = []
    for o in ds.orders.values():
        customer = ds.customers[o.customer_id]
        rows.append(
            {
                "id": o.id,
                "number": o.number,
                "customer": customer.name,
                "pickup_city": o.pickup.city,
                "delivery_city": o.delivery.city,
                "delivery_address": o.delivery.address,
                "delivery_window_start": _iso(o.delivery_window.start),
                "delivery_window_end": _iso(o.delivery_window.end),
                "priority": o.priority.value,
                "weight_kg": o.weight_kg,
                "pallets": o.pallets,
                "price_eur": o.price_eur,
                "status": status[o.id].value,
                "planning_status": o.status.value,
                "tour_id": o.tour_id,
                "driver_id": o.driver_id,
            }
        )
    return rows
