"""Schreibende Befehle: Stammdaten, Aufträge und Touren.

Jeder Befehl läuft innerhalb von ``Workspace.change`` (Sperre, Protokoll, Persistenz).
Regel: erst vollständig prüfen und berechnen, dann den Bestand verändern – schlägt eine
Prüfung fehl, bleibt der Arbeitsbereich unverändert (``TmsError``).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from ..timeplan import LOCAL_TZ
from .config import TmsConfig
from .dataset import Dataset
from .demo import local_dt, order_price, time_window
from .domain import (
    ACTIVE_TOUR_STATUSES,
    Absence,
    CostBreakdown,
    Customer,
    Depot,
    Driver,
    DriverStatus,
    InvalidTransition,
    Location,
    MaintenanceEntry,
    Order,
    OrderStatus,
    PlannedBreak,
    Priority,
    StatusChange,
    TimeWindow,
    Tour,
    TourStatus,
    TourStop,
    Vehicle,
    VehicleAvailability,
    check_transition,
)
from .execution import DONE, evaluate_tour, freeze, set_resume_plan
from .geo import haversine_km
from .geocode import lookup_city
from .live import TourLive
from .planning import PlanStop, TourPlan, plan_tour
from .runtime import Snapshot
from .schemas import (
    AbsenceIn,
    CustomerIn,
    DepotIn,
    DriverIn,
    LocationIn,
    MaintenanceIn,
    OrderIn,
    TourIn,
    TourPatch,
    VehicleIn,
)

PAST_TOLERANCE = timedelta(minutes=5)
MAX_TOUR_HOURS = 10.0


class TmsError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _get(items: dict, key: str | None, label: str):  # type: ignore[no-untyped-def]  # noqa: ANN202
    obj = items.get(key or "")
    if obj is None:
        raise TmsError(f"{label} nicht gefunden", 404)
    return obj


def _transition(order: Order, target: OrderStatus, at: datetime, note: str | None) -> None:
    if order.status == target:
        return
    try:
        check_transition(order.status, target)
    except InvalidTransition as exc:
        raise TmsError(f"{order.number}: {exc}", 409) from exc
    order.status = target
    order.history.append(StatusChange(at=at, status=target, note=note))


def _unique_id(existing: dict, ds: Dataset, key: str, fmt: str) -> str:  # type: ignore[type-arg]
    while True:
        candidate = fmt.format(n=ds.next_number(key))
        if candidate not in existing:
            return candidate


def location(loc: LocationIn) -> Location:
    """Eingabeort übernehmen; fehlende Koordinaten aus dem Ortsverzeichnis (Stadtzentrum)."""
    lat, lng, city = loc.lat, loc.lng, loc.city
    if lat is None or lng is None:
        hit = lookup_city(loc.city)
        if hit is None:
            raise TmsError(
                f"Keine Koordinaten für „{loc.name}“: Adresse über die Suche auswählen "
                "oder Breite/Länge angeben",
                422,
            )
        city, lat, lng = hit
    return Location(name=loc.name, address=loc.address, city=city, lat=lat, lng=lng)


# =========================================================================== Stammdaten


def _check_depot(ds: Dataset, depot_id: str | None) -> None:
    if depot_id is not None and depot_id not in ds.depots:
        raise TmsError("Depot nicht gefunden", 422)


def save_customer(s: Snapshot, data: CustomerIn, customer_id: str | None = None) -> Customer:
    ds = s.dataset
    _check_depot(ds, data.depot_id)
    sites = [location(site) for site in data.sites]
    fields = data.model_dump(exclude={"sites"})
    if customer_id is None:
        cid = _unique_id(ds.customers, ds, "customer", "C-{n:03d}")
        customer = Customer(id=cid, sites=sites, **fields)
    else:
        old = _get(ds.customers, customer_id, "Kunde")
        customer = old.model_copy(update={**fields, "sites": sites})
    ds.customers[customer.id] = customer
    s.mark("customers", customer)
    s.audit["entity_id"] = customer.id
    return customer


def delete_customer(s: Snapshot, customer_id: str) -> None:
    ds = s.dataset
    _get(ds.customers, customer_id, "Kunde")
    if any(o.customer_id == customer_id for o in ds.orders.values()):
        raise TmsError("Kunde hat Aufträge – bitte stattdessen deaktivieren", 409)
    del ds.customers[customer_id]
    s.mark("customers", None, customer_id)


def save_depot(s: Snapshot, data: DepotIn, depot_id: str | None = None) -> Depot:
    ds = s.dataset
    loc = location(data.location)
    if depot_id is None:
        if data.code:
            new_id = f"D-{data.code}"
            if new_id in ds.depots:
                raise TmsError("Depotkürzel ist bereits vergeben", 409)
        else:
            new_id = _unique_id(ds.depots, ds, "depot", "D-{n:03d}")
        depot = Depot(
            id=new_id,
            name=data.name,
            location=loc,
            opening_from=data.opening_from,
            opening_to=data.opening_to,
            active=data.active,
        )
    else:
        old = _get(ds.depots, depot_id, "Depot")
        depot = old.model_copy(
            update={
                "name": data.name,
                "location": loc,
                "opening_from": data.opening_from,
                "opening_to": data.opening_to,
                "active": data.active,
            }
        )
    if depot.opening_from > depot.opening_to:
        raise TmsError(
            "Öffnungszeit: Beginn muss vor dem Ende liegen (gleiche Zeiten = rund um die Uhr)", 422
        )
    ds.depots[depot.id] = depot
    s.mark("depots", depot)
    s.audit["entity_id"] = depot.id
    return depot


def delete_depot(s: Snapshot, depot_id: str) -> None:
    ds = s.dataset
    _get(ds.depots, depot_id, "Depot")
    used = (
        any(v.depot_id == depot_id for v in ds.vehicles.values())
        or any(d.depot_id == depot_id for d in ds.drivers.values())
        or any(t.depot_id == depot_id for t in ds.tours.values())
        or any(o.depot_id == depot_id for o in ds.orders.values())
    )
    if used:
        raise TmsError("Depot wird noch verwendet – bitte stattdessen deaktivieren", 409)
    del ds.depots[depot_id]
    s.mark("depots", None, depot_id)


def _link_vehicle_driver(s: Snapshot, vehicle: Vehicle, driver_id: str | None) -> None:
    """Feste Zuordnung Fahrzeug <-> Fahrer beidseitig konsistent halten."""
    ds = s.dataset
    for d in ds.drivers.values():
        if d.vehicle_id == vehicle.id and d.id != driver_id:
            d.vehicle_id = None
            s.mark("drivers", d)
    if driver_id is not None:
        driver = ds.drivers[driver_id]
        for v in ds.vehicles.values():
            if v.driver_id == driver_id and v.id != vehicle.id:
                v.driver_id = None
                s.mark("vehicles", v)
        if driver.vehicle_id != vehicle.id:
            driver.vehicle_id = vehicle.id
            s.mark("drivers", driver)
    vehicle.driver_id = driver_id


def _maintenance_text(v: Vehicle, day: date) -> str:
    rest = v.maintenance_due_km - v.odometer_km
    if v.availability == VehicleAvailability.MAINTENANCE:
        return "In Wartung"
    if rest <= 0 or (v.maintenance_due_date and v.maintenance_due_date < day):
        return "Wartung überfällig"
    if rest < 3000 or (v.maintenance_due_date and v.maintenance_due_date <= day + timedelta(14)):
        return f"Wartung fällig in {max(0, rest // 100 * 100)} km"
    return "Ok"


def save_vehicle(s: Snapshot, data: VehicleIn, vehicle_id: str | None = None) -> Vehicle:
    ds = s.dataset
    _check_depot(ds, data.depot_id)
    try:
        vt = s.config.vehicle_type(data.type_code)
    except KeyError as exc:
        raise TmsError("Unbekannter Fahrzeugtyp", 422) from exc
    if data.driver_id is not None:
        driver = _get(ds.drivers, data.driver_id, "Fahrer")
        if vt.license_class not in driver.license_classes:
            raise TmsError(
                f"{driver.name} besitzt keine Fahrerlaubnis der Klasse {vt.license_class}", 422
            )
    plate = data.plate.upper()
    if any(v.plate == plate and v.id != vehicle_id for v in ds.vehicles.values()):
        raise TmsError("Kennzeichen ist bereits vorhanden", 409)
    fields = data.model_dump(exclude={"type_code", "driver_id", "plate", "availability"})
    availability = VehicleAvailability(data.availability)
    if vehicle_id is None:
        vid = _unique_id(ds.vehicles, ds, "vehicle", "V-{n:03d}")
        vehicle = Vehicle(
            id=vid,
            plate=plate,
            type=vt,
            availability=availability,
            maintenance_status="Ok",
            **fields,
        )
    else:
        old = _get(ds.vehicles, vehicle_id, "Fahrzeug")
        if old.availability == VehicleAvailability.IN_USE and data.availability == "available":
            availability = VehicleAvailability.IN_USE
        vehicle = old.model_copy(
            update={**fields, "plate": plate, "type": vt, "availability": availability}
        )
    vehicle.maintenance_status = _maintenance_text(vehicle, s.dataset.day)
    ds.vehicles[vehicle.id] = vehicle
    _link_vehicle_driver(s, vehicle, data.driver_id)
    s.mark("vehicles", vehicle)
    s.audit["entity_id"] = vehicle.id
    return vehicle


def delete_vehicle(s: Snapshot, vehicle_id: str) -> None:
    ds = s.dataset
    vehicle = _get(ds.vehicles, vehicle_id, "Fahrzeug")
    if any(t.vehicle_id == vehicle_id for t in ds.tours.values()):
        raise TmsError("Fahrzeug ist Touren zugeordnet – bitte stattdessen deaktivieren", 409)
    _link_vehicle_driver(s, vehicle, None)
    del ds.vehicles[vehicle_id]
    s.mark("vehicles", None, vehicle_id)


def add_maintenance(s: Snapshot, vehicle_id: str, data: MaintenanceIn) -> Vehicle:
    vehicle = _get(s.dataset.vehicles, vehicle_id, "Fahrzeug")
    entry = MaintenanceEntry(
        day=data.day,
        kind=data.kind,
        odometer_km=data.odometer_km,
        note=data.note,
        cost_eur=data.cost_eur,
    )
    vehicle.maintenance_log.insert(0, entry)
    if data.odometer_km is not None and data.odometer_km > vehicle.odometer_km:
        vehicle.odometer_km = data.odometer_km
    if data.next_due_km is not None:
        vehicle.maintenance_due_km = data.next_due_km
    if data.next_due_date is not None:
        vehicle.maintenance_due_date = data.next_due_date
    if data.release_vehicle and vehicle.availability in (
        VehicleAvailability.MAINTENANCE,
        VehicleAvailability.BREAKDOWN,
    ):
        vehicle.availability = VehicleAvailability.AVAILABLE
    vehicle.maintenance_status = _maintenance_text(vehicle, s.dataset.day)
    s.mark("vehicles", vehicle)
    return vehicle


def save_driver(s: Snapshot, data: DriverIn, driver_id: str | None = None) -> Driver:
    ds = s.dataset
    _check_depot(ds, data.depot_id)
    if data.shift_start == data.shift_end:
        raise TmsError("Schicht: Beginn und Ende dürfen nicht gleich sein", 422)
    vehicle = None
    if data.vehicle_id is not None:
        vehicle = _get(ds.vehicles, data.vehicle_id, "Fahrzeug")
        if vehicle.type.license_class not in data.license_classes:
            raise TmsError(
                f"Für {vehicle.plate} ist die Fahrerlaubnisklasse "
                f"{vehicle.type.license_class} erforderlich",
                422,
            )
    fields = data.model_dump(exclude={"status", "vehicle_id"})
    status = DriverStatus(data.status)
    if driver_id is None:
        did = _unique_id(ds.drivers, ds, "driver", "F-{n:03d}")
        driver = Driver(id=did, status=status, **fields)
    else:
        old = _get(ds.drivers, driver_id, "Fahrer")
        driver = old.model_copy(update={**fields, "status": status})
        if data.status == "unavailable" and not driver.absence_reason:
            driver.absence_reason = "nicht verfügbar"
        elif data.status != "unavailable":
            driver.absence_reason = None
    ds.drivers[driver.id] = driver
    # Fahrzeugzuordnung beidseitig pflegen
    for v in ds.vehicles.values():
        if v.driver_id == driver.id and (vehicle is None or v.id != vehicle.id):
            v.driver_id = None
            s.mark("vehicles", v)
    driver.vehicle_id = None
    if vehicle is not None:
        _link_vehicle_driver(s, vehicle, driver.id)
        s.mark("vehicles", vehicle)
    s.mark("drivers", driver)
    s.audit["entity_id"] = driver.id
    return driver


def delete_driver(s: Snapshot, driver_id: str) -> None:
    ds = s.dataset
    _get(ds.drivers, driver_id, "Fahrer")
    if any(t.driver_id == driver_id for t in ds.tours.values()):
        raise TmsError("Fahrer ist Touren zugeordnet – bitte stattdessen deaktivieren", 409)
    for v in ds.vehicles.values():
        if v.driver_id == driver_id:
            v.driver_id = None
            s.mark("vehicles", v)
    for u in ds.users.values():
        if u.driver_id == driver_id:
            u.driver_id = None
            s.mark("users", u)
    del ds.drivers[driver_id]
    s.mark("drivers", None, driver_id)


def add_absence(s: Snapshot, driver_id: str, data: AbsenceIn) -> Driver:
    driver = _get(s.dataset.drivers, driver_id, "Fahrer")
    if data.end < data.start:
        raise TmsError("Abwesenheit: Ende liegt vor dem Beginn", 422)
    clash = [
        t.number
        for t in s.dataset.tours.values()
        if t.driver_id == driver_id
        and t.status in ACTIVE_TOUR_STATUSES
        and data.start <= t.service_date <= data.end
    ]
    if clash:
        raise TmsError(
            f"Fahrer ist im Zeitraum eingeplant ({', '.join(clash)}) – Touren zuerst umplanen",
            409,
        )
    driver.absences.append(Absence(start=data.start, end=data.end, reason=data.reason))
    driver.absences.sort(key=lambda a: a.start)
    s.mark("drivers", driver)
    return driver


def remove_absence(s: Snapshot, driver_id: str, index: int) -> Driver:
    driver = _get(s.dataset.drivers, driver_id, "Fahrer")
    if not 0 <= index < len(driver.absences):
        raise TmsError("Abwesenheit nicht gefunden", 404)
    del driver.absences[index]
    s.mark("drivers", driver)
    return driver


# =========================================================================== Aufträge


def _nearest_depot(ds: Dataset, loc: Location) -> Depot:
    depots = [d for d in ds.depots.values() if d.active] or list(ds.depots.values())
    if not depots:
        raise TmsError("Kein Depot angelegt – bitte zuerst ein Depot erfassen", 422)
    return min(depots, key=lambda d: haversine_km(d.location.lat, d.location.lng, loc.lat, loc.lng))


def _window(day: date, start: str, end: str) -> TimeWindow:
    if end <= start:
        raise TmsError("Lieferzeitfenster: Beginn muss vor dem Ende liegen", 422)
    return TimeWindow(start=local_dt(day, start), end=local_dt(day, end))


def _order_values(s: Snapshot, data: OrderIn) -> dict[str, object]:
    ds = s.dataset
    customer = _get(ds.customers, data.customer_id, "Kunde")
    if not customer.active:
        raise TmsError("Kunde ist deaktiviert", 422)
    delivery = location(data.delivery)
    depot_id = data.depot_id or customer.depot_id
    depot = ds.depots.get(depot_id or "") or _nearest_depot(ds, delivery)
    window = _window(data.delivery_date, data.window_from, data.window_to)
    if window.end < s.now:
        raise TmsError("Lieferzeitfenster liegt in der Vergangenheit", 422)
    price = data.price_eur
    if price is None:
        price = order_price(customer, depot, delivery, data.pallets, s.config)
    return {
        "customer_id": customer.id,
        "depot_id": depot.id,
        "pickup": depot.location,
        "delivery": delivery,
        "pickup_window": TimeWindow(
            start=max(s.now, window.start - timedelta(hours=8)),
            end=max(s.now, window.start - timedelta(minutes=30)),
        ),
        "delivery_window": window,
        "priority": Priority(data.priority),
        "weight_kg": data.weight_kg,
        "volume_m3": data.volume_m3
        if data.volume_m3 is not None
        else round(data.pallets * 1.55, 2),
        "pallets": data.pallets,
        "loading_minutes": (
            data.loading_minutes
            if data.loading_minutes is not None
            else min(30.0, 5 + 2 * data.pallets)
        ),
        "unloading_minutes": (
            data.unloading_minutes
            if data.unloading_minutes is not None
            else min(45.0, 10 + 2.5 * data.pallets)
        ),
        "requirements": [r for r in data.requirements if r],
        "notes": data.notes,
        "reference": data.reference,
        "price_eur": round(price, 2),
    }


def create_order(s: Snapshot, data: OrderIn) -> Order:
    ds = s.dataset
    values = _order_values(s, data)
    day = s.now.astimezone(LOCAL_TZ).date()
    number = _unique_id(ds.orders, ds, f"order-{day:%y%m%d}", f"TA-{day:%y%m%d}-{{n:03d}}")
    history = [StatusChange(at=s.now, status=OrderStatus.NEW, note="manuell erfasst")]
    status = OrderStatus(data.status)
    if status == OrderStatus.OPEN:
        history.append(StatusChange(at=s.now, status=OrderStatus.OPEN, note="zur Disposition"))
    order = Order(
        id=number,
        number=number,
        status=status,
        created_at=s.now,
        history=history,
        **values,  # type: ignore[arg-type]
    )
    ds.orders[order.id] = order
    s.mark("orders", order)
    s.audit["entity_id"] = order.id
    return order


def update_order(s: Snapshot, order_id: str, data: OrderIn) -> Order:
    ds = s.dataset
    order = _get(ds.orders, order_id, "Auftrag")
    if order.status in (OrderStatus.DELIVERED, OrderStatus.CANCELLED):
        raise TmsError("Abgeschlossene oder stornierte Aufträge sind nicht änderbar", 409)
    tour = ds.tours.get(order.tour_id or "")
    if tour is not None and is_started(tour, s.now, s.config):
        raise TmsError("Auftrag ist in Ausführung – Änderung nur über die Tour möglich", 409)
    values = _order_values(s, data)
    updated = order.model_copy(update=values)
    updated.history = [
        *order.history,
        StatusChange(at=s.now, status=order.status, note="Auftragsdaten geändert"),
    ]
    if tour is not None:
        if updated.depot_id != tour.depot_id:
            raise TmsError("Depotwechsel nur außerhalb einer Tour möglich", 409)
        orders = [updated if o.id == order.id else o for o in _tour_orders(ds, tour)]
        new_tour, _ = _rebuild(s, tour, orders, optimize=True)
        _store_tour(s, new_tour)
    ds.orders[order.id] = updated
    s.mark("orders", updated)
    return updated


def set_order_status(s: Snapshot, order_id: str, target: str, note: str | None) -> Order:
    ds = s.dataset
    order = _get(ds.orders, order_id, "Auftrag")
    status = OrderStatus(target)
    tour = ds.tours.get(order.tour_id or "")
    if status == OrderStatus.CANCELLED and tour is not None:
        if is_started(tour, s.now, s.config):
            raise TmsError(
                "Auftrag ist in Ausführung – bitte zuerst aus der laufenden Tour nehmen", 409
            )
        remaining = [o for o in _tour_orders(ds, tour) if o.id != order.id]
        if remaining:
            new_tour, _ = _rebuild(s, tour, remaining, optimize=True)
            _store_tour(s, new_tour)
        else:
            _cancel_tour_obj(s, tour, "letzter Auftrag storniert")
        order.tour_id = None
        order.driver_id = None
        # über "open" stornieren, damit der Statusautomat gültig bleibt
        if order.status in (OrderStatus.PLANNED, OrderStatus.ASSIGNED):
            _transition(order, OrderStatus.OPEN, s.now, "aus Tour entfernt")
    if status == OrderStatus.NEW and order.status == OrderStatus.OPEN:
        raise TmsError("Freigegebene Aufträge können nicht auf „neu“ zurückgesetzt werden", 409)
    _transition(order, status, s.now, note)
    s.mark("orders", order)
    return order


CSV_COLUMNS = (
    "kunde",
    "empfaenger",
    "lieferadresse",
    "ort",
    "lat",
    "lng",
    "datum",
    "von",
    "bis",
    "paletten",
    "gewicht_kg",
    "prioritaet",
    "referenz",
    "hinweise",
)
PRIORITY_ALIASES = {
    "": "normal",
    "normal": "normal",
    "hoch": "high",
    "high": "high",
    "dringend": "urgent",
    "urgent": "urgent",
}


def _parse_date(text: str) -> date:
    text = text.strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Datum „{text}“ nicht erkannt (TT.MM.JJJJ oder JJJJ-MM-TT)")


def _num(text: str) -> float:
    return float(text.strip().replace(",", "."))


def import_orders_csv(s: Snapshot, content: str, dry_run: bool) -> dict[str, object]:
    """CSV-Import (Trennzeichen ; oder ,). Geokodierung nur über das Ortsverzeichnis bzw.
    angegebene Koordinaten (keine Massenabfragen bei Online-Diensten)."""
    ds = s.dataset
    sample = content[:2000]
    delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")), delimiter=delimiter)
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in ("kunde", "ort", "datum", "von", "bis", "paletten") if c not in header]
    if missing:
        raise TmsError(f"Pflichtspalten fehlen: {', '.join(missing)}", 422)
    by_name = {c.name.casefold(): c for c in ds.customers.values()}
    rows: list[OrderIn] = []
    errors: list[dict[str, object]] = []
    for line, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        try:
            customer = ds.customers.get(row["kunde"]) or by_name.get(row["kunde"].casefold())
            if customer is None:
                raise ValueError(f"Kunde „{row['kunde']}“ unbekannt (Name oder Kunden-ID)")
            lat = _num(row["lat"]) if row.get("lat") else None
            lng = _num(row["lng"]) if row.get("lng") else None
            if lat is None and lookup_city(row["ort"]) is None:
                raise ValueError(
                    f"Ort „{row['ort']}“ nicht im Ortsverzeichnis – bitte lat/lng angeben"
                )
            pallets = int(_num(row["paletten"]))
            prio = PRIORITY_ALIASES.get(row.get("prioritaet", "").casefold())
            if prio is None:
                raise ValueError("Priorität: normal, hoch oder dringend")
            data = OrderIn(
                customer_id=customer.id,
                delivery=LocationIn(
                    name=row.get("empfaenger") or customer.name,
                    address=row.get("lieferadresse", ""),
                    city=row["ort"],
                    lat=lat,
                    lng=lng,
                ),
                delivery_date=_parse_date(row["datum"]),
                window_from=row["von"].zfill(5),
                window_to=row["bis"].zfill(5),
                pallets=pallets,
                weight_kg=_num(row["gewicht_kg"]) if row.get("gewicht_kg") else pallets * 350.0,
                priority=prio,  # type: ignore[arg-type]
                reference=row.get("referenz") or None,
                notes=row.get("hinweise") or None,
            )
            _order_values(s, data)  # vollständige Prüfung ohne Anlage
            rows.append(data)
        except (ValueError, KeyError, TmsError) as exc:
            message = exc.message if isinstance(exc, TmsError) else str(exc)
            if hasattr(exc, "errors"):
                message = "; ".join(
                    f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}"
                    for e in exc.errors()  # type: ignore[union-attr]
                )
            errors.append({"line": line, "error": message})
    if len(rows) + len(errors) > 500:
        raise TmsError("Höchstens 500 Zeilen je Import", 422)
    created: list[str] = []
    if not dry_run and not errors:
        for data in rows:
            created.append(create_order(s, data).id)
        s.audit["detail"] = f"{len(created)} Aufträge importiert"
    return {
        "valid": len(rows),
        "errors": errors,
        "created": created,
        "dry_run": dry_run or bool(errors),
    }


# =========================================================================== Touren


def is_started(tour: Tour, now: datetime, config: TmsConfig) -> bool:
    if tour.status in (TourStatus.IN_PROGRESS, TourStatus.COMPLETED, TourStatus.ABORTED):
        return True
    if tour.status in (TourStatus.DRAFT, TourStatus.CANCELLED):
        return False
    if tour.execution.mode == "reported":
        return tour.execution.started_at is not None
    return now >= tour.planned_start


def _tour_orders(ds: Dataset, tour: Tour) -> list[Order]:
    return [ds.orders[s.order_id] for s in tour.stops if s.order_id and s.order_id in ds.orders]


LICENSE_ORDER = ("B", "C1", "C1E", "C", "CE")


def _overlap(
    ds: Dataset, attr: str, res_id: str, start: datetime, end: datetime, exclude: str | None
) -> Tour | None:
    for t in ds.tours.values():
        if t.id == exclude or t.status not in ACTIVE_TOUR_STATUSES:
            continue
        if getattr(t, attr) == res_id and t.planned_start < end and start < t.planned_end:
            return t
    return None


def check_resources(
    s: Snapshot,
    *,
    tour_id: str | None,
    depot: Depot,
    vehicle: Vehicle,
    driver: Driver,
    start: datetime,
    end: datetime,
    orders: Iterable[Order],
    check_past: bool = True,
) -> list[str]:
    """Harte Regeln -> TmsError; weiche Regeln -> Warnhinweise."""
    ds = s.dataset
    orders = list(orders)
    day = start.astimezone(LOCAL_TZ).date()
    vt = vehicle.type
    if not vehicle.active:
        raise TmsError(f"Fahrzeug {vehicle.plate} ist deaktiviert", 422)
    if not driver.active:
        raise TmsError(f"Fahrer {driver.name} ist deaktiviert", 422)
    if vehicle.availability in (VehicleAvailability.MAINTENANCE, VehicleAvailability.BREAKDOWN):
        label = "in Wartung" if vehicle.availability == "maintenance" else "ausgefallen"
        raise TmsError(f"Fahrzeug {vehicle.plate} ist {label}", 422)
    absence = driver.absence_on(day)
    if absence is not None:
        raise TmsError(f"{driver.name} ist am {day:%d.%m.%Y} abwesend ({absence.reason})", 422)
    if driver.status == DriverStatus.UNAVAILABLE:
        raise TmsError(f"{driver.name} ist als nicht verfügbar gemeldet", 422)
    if vt.license_class not in driver.license_classes:
        raise TmsError(
            f"{driver.name} besitzt keine Fahrerlaubnis der Klasse {vt.license_class}", 422
        )
    weight = sum(o.weight_kg for o in orders)
    pallets = sum(o.pallets for o in orders)
    if weight > vt.payload_kg:
        raise TmsError(f"Nutzlast überschritten: {weight:.0f} kg > {vt.payload_kg} kg", 422)
    if pallets > vt.pallets:
        raise TmsError(f"Palettenstellplätze überschritten: {pallets} > {vt.pallets}", 422)
    if check_past and start < s.now - PAST_TOLERANCE:
        raise TmsError("Startzeit liegt in der Vergangenheit", 422)
    clash = _overlap(ds, "vehicle_id", vehicle.id, start, end, tour_id)
    if clash is not None:
        raise TmsError(
            f"Fahrzeug {vehicle.plate} ist bereits in Tour {clash.number} eingeplant", 409
        )
    clash = _overlap(ds, "driver_id", driver.id, start, end, tour_id)
    if clash is not None:
        raise TmsError(f"{driver.name} ist bereits in Tour {clash.number} eingeplant", 409)

    warnings: list[str] = []
    if vehicle.depot_id != depot.id:
        warnings.append(f"Fahrzeug {vehicle.plate} ist einem anderen Depot zugeordnet")
    if driver.depot_id != depot.id:
        warnings.append(f"{driver.name} ist einem anderen Depot zugeordnet")
    shift_from, shift_to = time_window(day, driver.shift_start, driver.shift_end)
    if start < shift_from or end > shift_to:
        warnings.append(
            f"Tour liegt außerhalb der Schicht von {driver.name} "
            f"({driver.shift_start}–{driver.shift_end} Uhr)"
        )
    open_from, open_to = time_window(day, depot.opening_from, depot.opening_to)
    if start < open_from or end > open_to:
        warnings.append(
            f"Tour liegt außerhalb der Depotöffnungszeit ({depot.opening_from}–{depot.opening_to})"
        )
    hours = (end - start).total_seconds() / 3600
    if hours > MAX_TOUR_HOURS:
        warnings.append(f"Einsatzdauer {hours:.1f} h überschreitet 10 h (§ 3 ArbZG) – Tour teilen")
    if vehicle.maintenance_due_date and vehicle.maintenance_due_date <= day:
        warnings.append(f"Wartung für {vehicle.plate} ist fällig")
    for o in orders:
        if o.requirements:
            warnings.append(f"{o.number}: Anforderungen prüfen ({', '.join(o.requirements)})")
    return warnings


def _plan(
    s: Snapshot,
    depot: Depot,
    vehicle: Vehicle,
    orders: list[Order],
    start: datetime,
    optimize: bool,
) -> TourPlan:
    loading = min(60.0, sum(o.loading_minutes for o in orders))
    points = [PlanStop(depot.location, loading, "depot_start")]
    points += [
        PlanStop(o.delivery, o.unloading_minutes, "delivery", o.id, o.delivery_window)
        for o in orders
    ]
    points.append(PlanStop(depot.location, 0.0, "depot_end"))
    return plan_tour(
        points,
        vehicle.type,
        start,
        s.config,
        use_windows=True,
        keep_order=not optimize,
        time_limit_s=1.0,
    )


def _check_orders(
    ds: Dataset, order_ids: list[str], depot: Depot, day: date, tour_id: str | None
) -> list[Order]:
    if len(set(order_ids)) != len(order_ids):
        raise TmsError("Auftrag mehrfach angegeben", 422)
    orders = []
    for oid in order_ids:
        o = _get(ds.orders, oid, f"Auftrag {oid}")
        if o.tour_id is not None and o.tour_id != tour_id:
            raise TmsError(f"{o.number} ist bereits Tour {o.tour_id} zugeordnet", 409)
        if o.tour_id is None and o.status != OrderStatus.OPEN:
            hint = " (erst freigeben)" if o.status == OrderStatus.NEW else ""
            raise TmsError(f"{o.number} ist nicht disponierbar: Status {o.status}{hint}", 409)
        if o.depot_id and o.depot_id != depot.id:
            raise TmsError(f"{o.number} gehört zu Depot {o.depot_id}", 422)
        if o.delivery_window.start.astimezone(LOCAL_TZ).date() != day:
            raise TmsError(f"{o.number}: Liefertag weicht vom Tourtag ab", 422)
        orders.append(o)
    return orders


def _new_tour_number(ds: Dataset, depot: Depot, day: date) -> str:
    suffix = depot.id.split("-", 1)[-1]
    key = f"tour-{day:%y%m%d}-{suffix}"
    return _unique_id(ds.tours, ds, key, f"T-{day:%y%m%d}-{suffix}{{n}}")


def preview_tour(s: Snapshot, data: TourIn, tour_id: str | None = None) -> dict[str, object]:
    """Planungsvorschau ohne Änderung (Zeiten, Kosten, Warnungen)."""
    ds = s.dataset
    depot = _get(ds.depots, data.depot_id, "Depot")
    vehicle = _get(ds.vehicles, data.vehicle_id, "Fahrzeug")
    driver = _get(ds.drivers, data.driver_id, "Fahrer")
    day = data.start.astimezone(LOCAL_TZ).date()
    errors: list[str] = []
    warnings: list[str] = []
    plan = None
    try:
        orders = _check_orders(ds, data.order_ids, depot, day, tour_id)
        plan = _plan(s, depot, vehicle, orders, data.start, data.optimize)
        warnings = check_resources(
            s,
            tour_id=tour_id,
            depot=depot,
            vehicle=vehicle,
            driver=driver,
            start=data.start,
            end=plan.stops[-1].planned_departure,
            orders=orders,
        )
    except TmsError as exc:
        errors.append(exc.message)
    if plan is None:
        return {"ok": False, "errors": errors, "warnings": warnings, "plan": None}
    warnings += plan.notes
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "plan": plan_view(plan, ds),
    }


def plan_view(plan: TourPlan, ds: Dataset) -> dict[str, object]:
    return {
        "start": plan.stops[0].planned_arrival.isoformat(),
        "end": plan.stops[-1].planned_departure.isoformat(),
        "distance_km": round(plan.summary.distance_km, 1),
        "drive_minutes": round(plan.summary.driving_minutes, 1),
        "cost": plan.planned_cost.model_dump(),
        "reference_distance_km": round(plan.reference.distance_km, 1),
        "reference_cost": plan.reference_cost.total_eur,
        "window_violations": plan.window_violations,
        "breaks": [
            {"after_sequence": b.after_sequence, "start": b.start.isoformat(), "minutes": b.minutes}
            for b in plan.breaks
        ],
        "stops": [
            {
                "sequence": st.sequence,
                "kind": st.kind,
                "order_id": st.order_id,
                "order_number": ds.orders[st.order_id].number if st.order_id in ds.orders else None,
                "name": st.location.name,
                "city": st.location.city,
                "arrival": st.planned_arrival.isoformat(),
                "departure": st.planned_departure.isoformat(),
                "window_start": st.window.start.isoformat() if st.window else None,
                "window_end": st.window.end.isoformat() if st.window else None,
                "late": bool(st.window and st.planned_arrival > st.window.end),
                "distance_km": st.distance_from_prev_km,
            }
            for st in plan.stops
        ],
    }


def _assign_orders(s: Snapshot, tour: Tour, orders: list[Order], status: OrderStatus) -> None:
    note = f"Tour {tour.number}"
    for o in orders:
        if o.status == OrderStatus.OPEN and status == OrderStatus.ASSIGNED:
            _transition(o, OrderStatus.PLANNED, s.now, note)
        _transition(
            o,
            status,
            s.now,
            note if status == OrderStatus.PLANNED else f"{note}, Fahrer {tour.driver_id}",
        )
        o.tour_id = tour.id
        o.driver_id = tour.driver_id
        s.mark("orders", o)


def create_tour(s: Snapshot, data: TourIn) -> tuple[Tour, list[str]]:
    ds = s.dataset
    depot = _get(ds.depots, data.depot_id, "Depot")
    vehicle = _get(ds.vehicles, data.vehicle_id, "Fahrzeug")
    driver = _get(ds.drivers, data.driver_id, "Fahrer")
    day = data.start.astimezone(LOCAL_TZ).date()
    orders = _check_orders(ds, data.order_ids, depot, day, None)
    plan = _plan(s, depot, vehicle, orders, data.start, data.optimize)
    warnings = check_resources(
        s,
        tour_id=None,
        depot=depot,
        vehicle=vehicle,
        driver=driver,
        start=data.start,
        end=plan.stops[-1].planned_departure,
        orders=orders,
    )
    number = _new_tour_number(ds, depot, day)
    tour = plan.to_tour(
        number,
        number,
        TourStatus.DRAFT,
        depot.id,
        driver.id,
        vehicle.id,
        orders,
        simulated=ds.simulated,
    )
    tour.notes = data.notes
    tour.optimizer = "OR-Tools (bestehender Routenoptimierer, Zeitfenster)"
    tour.history = [StatusChange(at=s.now, status=TourStatus.DRAFT, note="angelegt")]
    _assign_orders(s, tour, orders, OrderStatus.PLANNED)
    ds.tours[tour.id] = tour
    s.mark("tours", tour)
    s.audit["entity_id"] = tour.id
    return tour, warnings + plan.notes


def _rebuild(
    s: Snapshot,
    tour: Tour,
    orders: list[Order],
    *,
    optimize: bool,
    vehicle_id: str | None = None,
    driver_id: str | None = None,
    start: datetime | None = None,
) -> tuple[Tour, list[str]]:
    """Nicht gestartete Tour mit geänderten Daten neu planen (ohne den Bestand zu ändern)."""
    ds = s.dataset
    if not orders:
        raise TmsError("Eine Tour benötigt mindestens einen Auftrag", 422)
    depot = ds.depots[tour.depot_id]
    vehicle = _get(ds.vehicles, vehicle_id or tour.vehicle_id, "Fahrzeug")
    driver = _get(ds.drivers, driver_id or tour.driver_id, "Fahrer")
    moved = start is not None and start != tour.planned_start
    start = start or tour.planned_start
    plan = _plan(s, depot, vehicle, orders, start, optimize)
    warnings = check_resources(
        s,
        tour_id=tour.id,
        depot=depot,
        vehicle=vehicle,
        driver=driver,
        start=start,
        end=plan.stops[-1].planned_departure,
        orders=orders,
        check_past=moved,
    )
    new = plan.to_tour(
        tour.id,
        tour.number,
        tour.status,
        depot.id,
        driver.id,
        vehicle.id,
        orders,
        simulated=tour.simulated,
    )
    new.version = tour.version + (0 if tour.status == TourStatus.DRAFT else 1)
    new.rev = tour.rev + 1
    new.scenario = tour.scenario
    new.notes = tour.notes
    new.optimizer = tour.optimizer
    new.history = [
        *tour.history,
        StatusChange(at=s.now, status=tour.status, note=f"neu geplant (Version {new.version})"),
    ]
    return new, warnings + plan.notes


def _store_tour(s: Snapshot, tour: Tour) -> None:
    s.dataset.tours[tour.id] = tour
    s.mark("tours", tour)


def update_tour(s: Snapshot, tour_id: str, data: TourPatch) -> tuple[Tour, list[str]]:
    ds = s.dataset
    tour = _get(ds.tours, tour_id, "Tour")
    if tour.status not in ACTIVE_TOUR_STATUSES or is_started(tour, s.now, s.config):
        if (
            data.order_ids is None
            and data.vehicle_id is None
            and data.driver_id is None
            and data.start is None
        ):
            tour.notes = data.notes
            tour.rev += 1
            _store_tour(s, tour)
            return tour, []
        raise TmsError("Tour ist bereits gestartet oder abgeschlossen – nur Notizen änderbar", 409)
    day = (data.start or tour.planned_start).astimezone(LOCAL_TZ).date()
    current = _tour_orders(ds, tour)
    if data.order_ids is not None:
        orders = _check_orders(ds, data.order_ids, ds.depots[tour.depot_id], day, tour.id)
    else:
        orders = current
        if day != tour.service_date:
            _check_orders(ds, [o.id for o in orders], ds.depots[tour.depot_id], day, tour.id)
    new, warnings = _rebuild(
        s,
        tour,
        orders,
        optimize=data.optimize,
        vehicle_id=data.vehicle_id,
        driver_id=data.driver_id,
        start=data.start,
    )
    new.notes = data.notes if data.notes is not None else tour.notes
    keep = {o.id for o in orders}
    for o in current:
        if o.id not in keep:
            _release_order(s, o, f"aus Tour {tour.number} entfernt")
    status = OrderStatus.PLANNED if tour.status == TourStatus.DRAFT else OrderStatus.ASSIGNED
    _assign_orders(s, new, [o for o in orders], status)
    _store_tour(s, new)
    return new, warnings


def _release_order(s: Snapshot, order: Order, note: str) -> None:
    _transition(order, OrderStatus.OPEN, s.now, note)
    order.tour_id = None
    order.driver_id = None
    s.mark("orders", order)


def release_tour(s: Snapshot, tour_id: str) -> Tour:
    ds = s.dataset
    tour = _get(ds.tours, tour_id, "Tour")
    if tour.status != TourStatus.DRAFT:
        raise TmsError("Nur Entwürfe können freigegeben werden", 409)
    orders = _tour_orders(ds, tour)
    check_resources(
        s,
        tour_id=tour.id,
        depot=ds.depots[tour.depot_id],
        vehicle=_get(ds.vehicles, tour.vehicle_id, "Fahrzeug"),
        driver=_get(ds.drivers, tour.driver_id, "Fahrer"),
        start=tour.planned_start,
        end=tour.planned_end,
        orders=orders,
    )
    tour.status = TourStatus.ASSIGNED
    tour.rev += 1
    tour.history.append(StatusChange(at=s.now, status=TourStatus.RELEASED, note="freigegeben"))
    tour.history.append(
        StatusChange(at=s.now, status=TourStatus.ASSIGNED, note=f"Fahrer {tour.driver_id}")
    )
    _assign_orders(s, tour, orders, OrderStatus.ASSIGNED)
    _store_tour(s, tour)
    return tour


def unrelease_tour(s: Snapshot, tour_id: str) -> Tour:
    ds = s.dataset
    tour = _get(ds.tours, tour_id, "Tour")
    if tour.status not in (TourStatus.RELEASED, TourStatus.ASSIGNED) or is_started(
        tour, s.now, s.config
    ):
        raise TmsError(
            "Nur freigegebene, nicht gestartete Touren können zurückgenommen werden", 409
        )
    tour.status = TourStatus.DRAFT
    tour.rev += 1
    tour.history.append(
        StatusChange(at=s.now, status=TourStatus.DRAFT, note="Freigabe zurückgenommen")
    )
    for o in _tour_orders(ds, tour):
        _transition(o, OrderStatus.PLANNED, s.now, f"Tour {tour.number} zurückgenommen")
        s.mark("orders", o)
    _store_tour(s, tour)
    return tour


def _cancel_tour_obj(s: Snapshot, tour: Tour, reason: str) -> None:
    for o in _tour_orders(s.dataset, tour):
        _release_order(s, o, f"Tour {tour.number} storniert")
    tour.status = TourStatus.CANCELLED
    tour.rev += 1
    tour.history.append(StatusChange(at=s.now, status=TourStatus.CANCELLED, note=reason))
    _store_tour(s, tour)


def cancel_tour(s: Snapshot, tour_id: str, reason: str | None) -> Tour:
    tour = _get(s.dataset.tours, tour_id, "Tour")
    if tour.status not in ACTIVE_TOUR_STATUSES:
        raise TmsError("Tour ist bereits abgeschlossen oder storniert", 409)
    if is_started(tour, s.now, s.config):
        raise TmsError("Gestartete Touren können nicht storniert werden", 409)
    _cancel_tour_obj(s, tour, reason or "storniert")
    return tour


# ------------------------------------------------------------------ laufende Touren


def _scale(c: CostBreakdown, share: float) -> dict[str, float]:
    return {k: getattr(c, k) * share for k in ("fuel_eur", "labor_eur", "toll_eur", "vehicle_eur")}


def replan_started(
    s: Snapshot,
    tour: Tour,
    *,
    add: list[Order] | None = None,
    remove: set[str] | None = None,
    optimize: bool = True,
) -> tuple[Tour, TourLive]:
    """Restplan einer laufenden Tour ab der aktuellen Position neu berechnen.

    Erledigte Stopps bleiben unverändert (Ist-Zeiten). Liefert eine geänderte Kopie und
    die Auswertung vor der Änderung; der Bestand wird nicht verändert.
    """
    cfg, now = s.config, s.now
    add = add or []
    remove = remove or set()
    vehicle = _get(s.dataset.vehicles, tour.vehicle_id, "Fahrzeug")
    t = tour.model_copy(deep=True)
    before = evaluate_tour(tour, now, cfg)
    if t.execution.mode == "simulated":
        live, remaining = freeze(t, now, cfg)
        old_scenario = tour.execution.resume.scenario if tour.execution.resume else tour.scenario
    else:
        live = before
        cur = next((x for x in t.stops if x.exec_status == "arrived"), None)
        remaining = 0.0
        if cur is not None and cur.actual_arrival is not None:
            served = (now - cur.actual_arrival).total_seconds() / 60
            remaining = max(0.0, cur.service_minutes - served)
        old_scenario = None
    if live.phase in ("planned", "completed"):
        raise TmsError("Tour ist nicht in Ausführung", 409)
    if live.phase == "aborted" or t.execution.aborted_at is not None:
        raise TmsError("Tour ist unterbrochen (Ausfall) – Ersatzfahrzeug disponieren", 409)
    end = next((x for x in t.stops if x.kind == "depot_end"), None)
    if end is None or end.exec_status in DONE:
        raise TmsError("Tour ist bereits beendet", 409)
    arrived = next((x for x in t.stops if x.exec_status == "arrived"), None)
    if arrived is not None and arrived.order_id in remove:
        raise TmsError("Der aktuell bediente Stopp kann nicht entfernt werden", 409)
    open_stops = [
        x
        for x in t.stops
        if x.exec_status == "open" and x.kind != "depot_end" and x.order_id not in remove
    ]
    prefix = [x for x in t.stops if x.exec_status in DONE]
    if arrived is not None:
        start_loc = arrived.location
        start_kind, start_order = arrived.kind, arrived.order_id
    else:
        start_loc = Location(
            name="Aktuelle Position",
            address="",
            city="",
            lat=live.position[0],
            lng=live.position[1],
        )
        start_kind, start_order = "resume", None
    points = [PlanStop(start_loc, remaining, start_kind, start_order)]
    points += [
        PlanStop(x.location, x.service_minutes, x.kind, x.order_id, x.window) for x in open_stops
    ]
    points += [
        PlanStop(o.delivery, o.unloading_minutes, "delivery", o.id, o.delivery_window) for o in add
    ]
    points.append(PlanStop(end.location, 0.0, "depot_end"))
    plan = plan_tour(
        points,
        vehicle.type,
        now,
        cfg,
        use_windows=True,
        keep_order=not optimize,
        max_shift_minutes=None,
        time_limit_s=1.0,
    )
    rest = plan.stops if arrived is not None else plan.stops[1:]
    if arrived is not None:
        arrived.planned_departure = plan.stops[0].planned_departure
        rest = rest[1:]
    stops: list[TourStop] = [*prefix]
    if arrived is not None:
        stops.append(arrived)
    stops += rest
    for k, x in enumerate(stops):
        x.sequence = k
    offset = len(prefix) - (0 if arrived is not None else 1)
    kept_breaks = [b for b in t.breaks if b.start < now and b.after_sequence < len(prefix)]
    t.breaks = kept_breaks + [
        PlannedBreak(after_sequence=b.after_sequence + offset, start=b.start, minutes=b.minutes)
        for b in plan.breaks
    ]
    t.stops = stops
    t.planned_end = stops[-1].planned_departure
    orders = [s.dataset.orders[x.order_id] for x in stops if x.order_id in s.dataset.orders]
    share = min(1.0, live.driven_km / tour.distance_km) if tour.distance_km else 1.0
    fixed = vehicle.type.fixed_cost_per_day_eur
    prev = _scale(tour.planned_cost, share)
    prev["vehicle_eur"] = (tour.planned_cost.vehicle_eur - fixed) * share + fixed
    new_cost = plan.planned_cost
    parts = {
        "fuel_eur": prev["fuel_eur"] + new_cost.fuel_eur,
        "labor_eur": prev["labor_eur"] + new_cost.labor_eur,
        "toll_eur": prev["toll_eur"] + new_cost.toll_eur,
        "vehicle_eur": prev["vehicle_eur"] + new_cost.vehicle_eur - fixed,
    }
    t.planned_cost = CostBreakdown(
        **{k: round(v, 2) for k, v in parts.items()}, total_eur=round(sum(parts.values()), 2)
    )
    t.distance_km = round(live.driven_km + plan.summary.distance_km, 2)
    t.drive_minutes = round(live.driven_minutes + plan.summary.driving_minutes, 1)
    t.service_minutes = round(sum(x.service_minutes for x in stops), 1)
    t.revenue_eur = round(sum(o.price_eur for o in orders), 2)
    t.load_weight_kg = sum(o.weight_kg for o in orders)
    t.load_pallets = sum(o.pallets for o in orders)
    t.load_volume_m3 = round(sum(o.volume_m3 for o in orders), 2)
    t.window_violations_planned = plan.window_violations
    t.version += 1
    t.rev = tour.rev + 1
    t.history.append(
        StatusChange(
            at=now, status="replanned", note=f"Restplan neu berechnet (Version {t.version})"
        )
    )
    if t.execution.mode == "simulated":
        set_resume_plan(t, vehicle.type, now, cfg, remaining)
        resume = t.execution.resume
        if resume is not None and old_scenario is not None and old_scenario.kind == "delay":
            # verbleibender Anteil der simulierten Verkehrsbehinderung bleibt bestehen
            resume.scenario = old_scenario.model_copy(
                update={
                    "final_delay_minutes": old_scenario.final_delay_minutes * (1 - live.progress)
                }
            )
    return t, before


def change_tour_orders(
    s: Snapshot, tour_id: str, add_ids: list[str], remove_ids: list[str], optimize: bool
) -> tuple[Tour, list[str]]:
    ds = s.dataset
    tour = _get(ds.tours, tour_id, "Tour")
    if tour.status not in ACTIVE_TOUR_STATUSES:
        raise TmsError("Tour ist abgeschlossen oder storniert", 409)
    current = _tour_orders(ds, tour)
    current_ids = {o.id for o in current}
    unknown = [oid for oid in remove_ids if oid not in current_ids]
    if unknown:
        raise TmsError(f"Auftrag {unknown[0]} gehört nicht zur Tour", 422)
    add = _check_orders(
        ds,
        [i for i in add_ids if i not in current_ids],
        ds.depots[tour.depot_id],
        tour.service_date,
        tour.id,
    )
    if not is_started(tour, s.now, s.config):
        orders = [o for o in current if o.id not in remove_ids] + add
        new, warnings = _rebuild(s, tour, orders, optimize=optimize)
        status = OrderStatus.PLANNED if tour.status == TourStatus.DRAFT else OrderStatus.ASSIGNED
    else:
        removable = {x.order_id for x in tour.stops if x.exec_status == "open"}
        blocked = [oid for oid in remove_ids if oid not in removable]
        if blocked:
            raise TmsError(
                "Bereits zugestellte oder aktuelle Stopps können nicht entfernt werden", 409
            )
        new, _ = replan_started(s, tour, add=add, remove=set(remove_ids), optimize=optimize)
        vehicle = ds.vehicles[tour.vehicle_id or ""]
        orders = [ds.orders[x.order_id] for x in new.stops if x.order_id in ds.orders]
        if (
            sum(o.pallets for o in orders) > vehicle.type.pallets
            or sum(o.weight_kg for o in orders) > vehicle.type.payload_kg
        ):
            raise TmsError("Kapazität des Fahrzeugs reicht für die Zuladung nicht aus", 422)
        warnings = []
        if new.window_violations_planned:
            warnings.append(f"{new.window_violations_planned} Zeitfenster voraussichtlich verletzt")
        status = OrderStatus.ASSIGNED
    for o in current:
        if o.id in remove_ids:
            _release_order(s, o, f"aus Tour {tour.number} entfernt")
    _assign_orders(s, new, add, status)
    _store_tour(s, new)
    return new, warnings


def resume_aborted(s: Snapshot, tour_id: str) -> Tour:
    from .execution import ExecutionError, resume_after_abort, take_over

    tour = _get(s.dataset.tours, tour_id, "Tour")
    if tour.execution.mode == "simulated":
        take_over(tour, s.now, s.config)
    try:
        resume_after_abort(tour, s.now)
    except ExecutionError as exc:
        raise TmsError(str(exc), 409) from exc
    vehicle = s.dataset.vehicles.get(tour.vehicle_id or "")
    if vehicle is not None and vehicle.availability == VehicleAvailability.BREAKDOWN:
        vehicle.availability = VehicleAvailability.IN_USE
        s.mark("vehicles", vehicle)
    _store_tour(s, tour)
    return tour
