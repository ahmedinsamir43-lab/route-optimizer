"""Deterministischer Demodatensatz für Präsentationen (keine kostenpflichtigen Abfragen).

Der Datensatz ist technisch von Produktivdaten getrennt (``Dataset.source == "demo"``,
eigene Klasse, nie persistiert) und vollständig konsistent: Aufträge verweisen auf Kunden
und Touren, Touren auf Fahrer, Fahrzeuge und Aufträge, Kennzahlen werden ausschließlich
aus diesen Datensätzen berechnet.

Umfang (Standard): 5 Depots, 12 Kunden, 40 Fahrzeuge, 40 Fahrer, 100 aktuelle
Transportaufträge, rund 27 Touren am Demotag sowie eine abgeschlossene Historie über
``history_days`` Tage (archivierte Aufträge) für Trends und Vorperiodenvergleiche.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from ..timeplan import LOCAL_TZ
from .config import TmsConfig, load_config
from .domain import (
    Customer,
    Depot,
    Driver,
    DriverStatus,
    Location,
    Order,
    OrderStatus,
    Priority,
    Scenario,
    StatusChange,
    TimeWindow,
    Tour,
    TourStatus,
    Vehicle,
    VehicleAvailability,
)
from .geo import haversine_km
from .planning import PlanStop, plan_tour
from .reference_data import (
    CUSTOMERS,
    DEPOTS,
    FIRST_NAMES,
    LAST_NAMES,
    REGIONS,
    REQUIREMENTS,
    STREETS,
)

TOTAL_ORDERS = 100
VEHICLE_MIX = ["VAN35", "VAN35", "LKW75", "LKW75", "LKW75", "LKW12", "LKW12", "SZM40"]
LICENSES = {
    "B": ["B"],
    "C1": ["B", "C1"],
    "C": ["B", "C1", "C"],
    "CE": ["B", "C1", "C", "CE"],
}
# Abfahrtszeiten am Demotag (lokal); die Simulationsuhr startet um SIM_DAY_START.
TODAY_DEPARTURES = ["05:30", "06:00", "06:30", "07:00", "07:30", "08:00", "09:30", "11:00", "12:30"]
SIM_DAY_START = time(10, 30)


@dataclass
class Dataset:
    day: date
    source: str
    generated_at: datetime
    depots: dict[str, Depot]
    customers: dict[str, Customer]
    vehicles: dict[str, Vehicle]
    drivers: dict[str, Driver]
    orders: dict[str, Order]
    tours: dict[str, Tour]
    archive_orders: dict[str, Order] = field(default_factory=dict)
    history_tours: list[Tour] = field(default_factory=list)

    def all_tours(self) -> list[Tour]:
        return [*self.history_tours, *self.tours.values()]

    def order(self, order_id: str) -> Order:
        return self.orders.get(order_id) or self.archive_orders[order_id]


def local_dt(day: date, hhmm: str | time) -> datetime:
    t = hhmm if isinstance(hhmm, time) else time.fromisoformat(hhmm)
    return datetime.combine(day, t, tzinfo=LOCAL_TZ)


def _floor15(dt: datetime) -> datetime:
    return dt - timedelta(minutes=dt.minute % 15, seconds=dt.second, microseconds=dt.microsecond)


def _ceil15(dt: datetime) -> datetime:
    floored = _floor15(dt)
    return floored if floored == dt else floored + timedelta(minutes=15)


class _Builder:
    def __init__(self, day: date, config: TmsConfig) -> None:
        self.day = day
        self.config = config
        self.rng = random.Random(config.demo_seed + day.toordinal())
        self.order_seq = 0
        self.archive_seq = 0

    # ---------------------------------------------------------------- Stammdaten
    def depots(self) -> dict[str, Depot]:
        out = {}
        for depot_id, (name, city, lat, lng, _) in DEPOTS.items():
            out[depot_id] = Depot(
                id=depot_id,
                name=name,
                location=Location(
                    name=name, address=f"Logistikallee 1, {city}", city=city, lat=lat, lng=lng
                ),
            )
        return out

    def customers(self) -> dict[str, Customer]:
        out = {}
        for k, (name, segment, depot_id) in enumerate(CUSTOMERS, start=1):
            cities = self.rng.sample(REGIONS[depot_id], 4)
            sites = [
                Location(
                    name=f"{name} – Werk {city}",
                    address=f"{self.rng.choice(STREETS)} {self.rng.randint(2, 180)}, {city}",
                    city=city,
                    lat=lat + self.rng.uniform(-0.02, 0.02),
                    lng=lng + self.rng.uniform(-0.03, 0.03),
                )
                for city, lat, lng in cities
            ]
            cid = f"C-{k:03d}"
            out[cid] = Customer(id=cid, name=name, segment=segment, city=sites[0].city, sites=sites)
        return out

    def fleet(self) -> tuple[dict[str, Vehicle], dict[str, Driver]]:
        vehicles: dict[str, Vehicle] = {}
        drivers: dict[str, Driver] = {}
        names = [(f, la) for f in FIRST_NAMES for la in LAST_NAMES]
        self.rng.shuffle(names)
        k = 0
        for depot_id, (_, _, _, _, prefix) in DEPOTS.items():
            for code in VEHICLE_MIX:
                k += 1
                vt = self.config.vehicle_type(code)
                odometer = self.rng.randint(35_000, 420_000)
                vid, did = f"V-{k:03d}", f"F-{k:03d}"
                vehicles[vid] = Vehicle(
                    id=vid,
                    plate=f"{prefix}-TM {100 + k}",
                    type=vt,
                    depot_id=depot_id,
                    odometer_km=odometer,
                    availability=VehicleAvailability.AVAILABLE,
                    maintenance_status="ok",
                    maintenance_due_km=(odometer // 60_000 + 1) * 60_000,
                    driver_id=did,
                )
                first, last = names[k]
                drivers[did] = Driver(
                    id=did,
                    name=f"{first} {last}",
                    phone=f"+49 151 0000 {k:04d}",
                    email=f"{first.lower()}.{last.lower()}@demo-logistik.example",
                    license_classes=LICENSES[vt.license_class],
                    depot_id=depot_id,
                    shift_start="05:00",
                    shift_end="15:00",
                    status=DriverStatus.AVAILABLE,
                    vehicle_id=vid,
                )
        return vehicles, drivers

    # ---------------------------------------------------------------- Aufträge/Touren
    def _order(
        self,
        customer: Customer,
        site: Location,
        depot: Depot,
        max_weight: float | None,
        pallets: int,
        archived: bool,
        created: datetime,
    ) -> Order:
        if archived:
            self.archive_seq += 1
            number = f"TA-H{self.archive_seq:05d}"
        else:
            self.order_seq += 1
            number = f"TA-{self.day:%y%m%d}-{self.order_seq:03d}"
        weight = round(pallets * self.rng.uniform(180, 520))
        if max_weight is not None:
            weight = max(50, min(weight, round(max_weight)))
        road_km = (
            haversine_km(depot.location.lat, depot.location.lng, site.lat, site.lng)
            * self.config.detour_factor
        )
        price = 40 + 1.15 * road_km + 11 * pallets + (25 if pallets >= 10 else 0)
        requirements = []
        if self.rng.random() < 0.12:
            requirements.append(self.rng.choice(REQUIREMENTS))
        return Order(
            id=number,
            number=number,
            customer_id=customer.id,
            pickup=depot.location,
            delivery=site,
            # vorläufig; nach der Tourenplanung auf die geplanten Zeiten gesetzt
            pickup_window=TimeWindow(start=created, end=created),
            delivery_window=TimeWindow(start=created, end=created),
            priority=self.rng.choices(
                [Priority.NORMAL, Priority.HIGH, Priority.URGENT], weights=[78, 17, 5]
            )[0],
            weight_kg=float(weight),
            volume_m3=round(pallets * 1.55, 2),
            pallets=pallets,
            loading_minutes=min(30.0, 5 + 2 * pallets),
            unloading_minutes=min(45.0, 10 + 2.5 * pallets),
            requirements=requirements,
            price_eur=round(price, 2),
            status=OrderStatus.NEW,
            created_at=created,
            archived=archived,
        )

    def _tour(
        self,
        number: str,
        depot: Depot,
        vehicle: Vehicle,
        driver: Driver,
        customers: list[Customer],
        start: datetime,
        deliveries: int,
        archived: bool,
        time_limit_s: float,
    ) -> tuple[Tour, list[Order]]:
        vt = vehicle.type
        pallets_total = 0
        orders: list[Order] = []
        created = start - timedelta(days=1, hours=self.rng.randint(0, 20))
        for _ in range(deliveries):
            customer = self.rng.choice(customers)
            site = self.rng.choice(customer.sites)
            remaining = vt.pallets - pallets_total
            if remaining <= 0:
                break
            pallets = max(
                1,
                min(remaining, self.rng.randint(1, max(1, round(vt.pallets * 0.75 / deliveries)))),
            )
            free_weight = vt.payload_kg * 0.95 - sum(o.weight_kg for o in orders)
            if free_weight < 50:
                break
            pallets_total += pallets
            orders.append(
                self._order(customer, site, depot, free_weight, pallets, archived, created)
            )

        loading = min(60.0, sum(o.loading_minutes for o in orders))
        points = [PlanStop(depot.location, loading, "depot_start")]
        points += [PlanStop(o.delivery, o.unloading_minutes, "delivery", o.id) for o in orders]
        points.append(PlanStop(depot.location, 0.0, "depot_end"))
        plan = plan_tour(points, vt, start, self.config, time_limit_s=time_limit_s)

        tour_id = number
        for stop in plan.stops:
            if stop.kind != "delivery" or stop.order_id is None:
                continue
            order = next(o for o in orders if o.id == stop.order_id)
            a = stop.planned_arrival
            window = TimeWindow(
                start=_floor15(a - timedelta(minutes=self.rng.randint(30, 90))),
                end=_ceil15(a + timedelta(minutes=self.rng.randint(10, 75))),
            )
            stop.window = window
            order.delivery_window = window
            order.pickup_window = TimeWindow(start=start - timedelta(minutes=90), end=start)
            order.tour_id = tour_id
            order.driver_id = driver.id
        revenue = round(sum(o.price_eur for o in orders), 2)
        s = plan.summary
        tour = Tour(
            id=tour_id,
            number=number,
            status=TourStatus.COMPLETED if archived else TourStatus.ASSIGNED,
            depot_id=depot.id,
            driver_id=driver.id,
            vehicle_id=vehicle.id,
            stops=plan.stops,
            breaks=plan.breaks,
            planned_start=plan.stops[0].planned_arrival,
            planned_end=plan.stops[-1].planned_departure,
            distance_km=round(s.distance_km, 2),
            drive_minutes=round(s.driving_minutes, 1),
            service_minutes=round(s.service_minutes, 1),
            reference_distance_km=round(plan.reference.distance_km, 2),
            reference_drive_minutes=round(plan.reference.driving_minutes, 1),
            reference_cost=plan.reference_cost,
            planned_cost=plan.planned_cost,
            revenue_eur=revenue,
            load_weight_kg=sum(o.weight_kg for o in orders),
            load_pallets=sum(o.pallets for o in orders),
            load_volume_m3=round(sum(o.volume_m3 for o in orders), 2),
        )
        return tour, orders

    def _random_scenario(self) -> Scenario:
        r = self.rng.random()
        if r < 0.55:
            return Scenario(final_delay_minutes=self.rng.uniform(0, 6))
        if r < 0.82:
            return Scenario(kind="delay", final_delay_minutes=self.rng.uniform(15, 40))
        if r < 0.95:
            return Scenario(kind="delay", final_delay_minutes=self.rng.uniform(40, 95))
        return Scenario(
            kind="unplanned_stop",
            final_delay_minutes=self.rng.uniform(0, 5),
            event_at_share=self.rng.uniform(0.3, 0.7),
            event_minutes=self.rng.uniform(20, 45),
        )

    def history(
        self,
        depots: dict[str, Depot],
        customers: dict[str, Customer],
        vehicles: dict[str, Vehicle],
        drivers: dict[str, Driver],
    ) -> tuple[list[Tour], dict[str, Order]]:
        tours: list[Tour] = []
        archive: dict[str, Order] = {}
        by_depot = _by_depot(customers)
        for back in range(self.config.history_days, 0, -1):
            day = self.day - timedelta(days=back)
            weekday = day.weekday()
            if weekday == 6:
                continue  # sonntags kein Betrieb (Sonn- und Feiertagsfahrverbot, § 30 StVO)
            for depot_id, depot in depots.items():
                pairs = [v for v in vehicles.values() if v.depot_id == depot_id]
                count = self.rng.randint(1, 2) if weekday == 5 else self.rng.randint(3, 5)
                for k, vehicle in enumerate(self.rng.sample(pairs, count)):
                    start = local_dt(
                        day, f"{self.rng.randint(5, 9):02d}:{self.rng.choice([0, 30]):02d}"
                    )
                    number = f"T-{day:%y%m%d}-{depot_id[2:]}{k + 1}"
                    tour, orders = self._tour(
                        number,
                        depot,
                        vehicle,
                        drivers[vehicle.driver_id or ""],
                        by_depot[depot_id],
                        start,
                        self.rng.randint(2, 4),
                        archived=True,
                        time_limit_s=0.003,
                    )
                    tour.scenario = self._random_scenario()
                    tours.append(tour)
                    for o in orders:
                        o.status = OrderStatus.DELIVERED
                        archive[o.id] = o
        return tours, archive

    def today(
        self,
        depots: dict[str, Depot],
        customers: dict[str, Customer],
        vehicles: dict[str, Vehicle],
        drivers: dict[str, Driver],
    ) -> tuple[dict[str, Tour], dict[str, Order]]:
        by_depot = _by_depot(customers)
        tours: dict[str, Tour] = {}
        orders: dict[str, Order] = {}
        plan_per_depot = [6, 5, 6, 5, 5]
        for (depot_id, depot), count in zip(depots.items(), plan_per_depot, strict=True):
            fleet = [v for v in vehicles.values() if v.depot_id == depot_id]
            # zwei Fahrzeuge je Depot bleiben als Reserve bzw. in der Werkstatt
            chosen = self.rng.sample(fleet, count)
            departures = sorted(self.rng.sample(TODAY_DEPARTURES, count))
            for k, (vehicle, dep) in enumerate(zip(chosen, departures, strict=True)):
                number = f"T-{self.day:%y%m%d}-{depot_id[2:]}{k + 1}"
                tour, tour_orders = self._tour(
                    number,
                    depot,
                    vehicle,
                    drivers[vehicle.driver_id or ""],
                    by_depot[depot_id],
                    local_dt(self.day, dep),
                    self.rng.randint(2, 4),
                    archived=False,
                    time_limit_s=0.03,
                )
                tours[tour.id] = tour
                for o in tour_orders:
                    o.status = OrderStatus.ASSIGNED
                    o.history = [
                        StatusChange(at=o.created_at, status=OrderStatus.NEW),
                        StatusChange(
                            at=o.created_at + timedelta(minutes=20), status=OrderStatus.OPEN
                        ),
                        StatusChange(
                            at=o.created_at + timedelta(hours=2),
                            status=OrderStatus.PLANNED,
                            note=f"Tour {tour.number} (Optimierung)",
                        ),
                        StatusChange(
                            at=o.created_at + timedelta(hours=3),
                            status=OrderStatus.ASSIGNED,
                            note=f"Fahrer {tour.driver_id}",
                        ),
                    ]
                    orders[o.id] = o
                vehicles[vehicle.id].availability = VehicleAvailability.IN_USE
                tour.history = [
                    StatusChange(
                        at=tour.planned_start - timedelta(hours=14), status=TourStatus.DRAFT
                    ),
                    StatusChange(
                        at=tour.planned_start - timedelta(hours=13), status=TourStatus.RELEASED
                    ),
                    StatusChange(
                        at=tour.planned_start - timedelta(hours=12), status=TourStatus.ASSIGNED
                    ),
                ]
        self._assign_scenarios(tours)
        self._unplanned_orders(depots, customers, orders)
        return tours, orders

    def _assign_scenarios(self, tours: dict[str, Tour]) -> None:
        sim_start = local_dt(self.day, SIM_DAY_START)
        running = [t for t in tours.values() if t.planned_start < sim_start < t.planned_end]
        running.sort(key=lambda t: t.id)
        self.rng.shuffle(running)
        specials = [
            Scenario(kind="delay", final_delay_minutes=self.rng.uniform(55, 80)),
            Scenario(kind="delay", final_delay_minutes=self.rng.uniform(40, 55)),
            Scenario(kind="delay", final_delay_minutes=self.rng.uniform(14, 24)),
            Scenario(kind="delay", final_delay_minutes=self.rng.uniform(12, 20)),
            Scenario(kind="unplanned_stop", event_at_share=0.45, event_minutes=35),
            Scenario(kind="gps_lost", event_at_share=0.5, final_delay_minutes=4),
            Scenario(kind="deviation", event_at_share=0.4, final_delay_minutes=9),
            Scenario(kind="breakdown", event_at_share=0.55),
        ]
        for tour in tours.values():
            tour.scenario = Scenario(final_delay_minutes=self.rng.uniform(0, 6))
        for tour, scenario in zip(running, specials, strict=False):
            tour.scenario = scenario

    def _unplanned_orders(
        self,
        depots: dict[str, Depot],
        customers: dict[str, Customer],
        orders: dict[str, Order],
    ) -> None:
        customer_list = list(customers.values())
        created_base = local_dt(self.day, "07:00")
        remaining = TOTAL_ORDERS - len(orders)
        for k in range(remaining):
            customer = customer_list[k % len(customer_list)]
            depot_id = next(c[2] for c in CUSTOMERS if c[0] == customer.name)
            depot = depots[depot_id]
            site = self.rng.choice(customer.sites)
            created = created_base + timedelta(minutes=self.rng.randint(0, 200))
            order = self._order(customer, site, depot, None, self.rng.randint(1, 8), False, created)
            tomorrow = k % 3 != 0
            day = self.day + timedelta(days=1) if tomorrow else self.day
            start_h = self.rng.randint(7, 13) if tomorrow else self.rng.randint(14, 16)
            order.delivery_window = TimeWindow(
                start=local_dt(day, f"{start_h:02d}:00"),
                end=local_dt(day, f"{start_h + 2:02d}:00"),
            )
            order.pickup_window = TimeWindow(
                start=order.delivery_window.start - timedelta(hours=4),
                end=order.delivery_window.start - timedelta(hours=1),
            )
            if k < 2:
                order.status = OrderStatus.CANCELLED
            elif k % 4 == 0:
                order.status = OrderStatus.NEW
            else:
                order.status = OrderStatus.OPEN
            if not tomorrow and k >= 2:
                order.priority = Priority.URGENT if k % 2 == 0 else Priority.HIGH
            order.history = [StatusChange(at=created, status=OrderStatus.NEW)]
            if order.status != OrderStatus.NEW:
                order.history.append(
                    StatusChange(at=created + timedelta(minutes=15), status=order.status)
                )
            orders[order.id] = order


def _by_depot(customers: dict[str, Customer]) -> dict[str, list[Customer]]:
    out: dict[str, list[Customer]] = {d: [] for d in DEPOTS}
    for (name, _, depot_id), customer in zip(CUSTOMERS, customers.values(), strict=True):
        assert customer.name == name
        out[depot_id].append(customer)
    return out


def build_demo_dataset(day: date, config: TmsConfig | None = None) -> Dataset:
    config = config or load_config()
    b = _Builder(day, config)
    depots = b.depots()
    customers = b.customers()
    vehicles, drivers = b.fleet()
    history, archive = b.history(depots, customers, vehicles, drivers)
    tours, orders = b.today(depots, customers, vehicles, drivers)

    used_drivers = {t.driver_id for t in tours.values()}
    idle_vehicles = [
        v for v in vehicles.values() if v.availability == VehicleAvailability.AVAILABLE
    ]
    for v in idle_vehicles[:3]:
        v.availability = VehicleAvailability.MAINTENANCE
        v.maintenance_status = "Inspektion (geplant)"
    absent = ["Urlaub", "Arbeitsunfähig", "Schulung (BKrFQG)", "Tägliche Ruhezeit"]
    idle_drivers = [d for d in drivers.values() if d.id not in used_drivers]
    for d, reason in zip(idle_drivers, absent, strict=False):
        d.status = DriverStatus.UNAVAILABLE if "Ruhezeit" not in reason else DriverStatus.OFFLINE
        d.absence_reason = reason
    cutoff = day - timedelta(days=30)
    for d in drivers.values():
        d.completed_tours_30d = sum(
            1 for t in history if t.driver_id == d.id and t.planned_start.date() >= cutoff
        )
    for v in vehicles.values():
        due = v.maintenance_due_km - v.odometer_km
        if v.availability != VehicleAvailability.MAINTENANCE and due < 2_500:
            v.maintenance_status = f"Wartung fällig in {math.floor(due / 100) * 100} km"

    return Dataset(
        day=day,
        source="demo",
        generated_at=datetime.now(LOCAL_TZ),
        depots=depots,
        customers=customers,
        vehicles=vehicles,
        drivers=drivers,
        orders=orders,
        tours=tours,
        archive_orders=archive,
        history_tours=history,
    )
