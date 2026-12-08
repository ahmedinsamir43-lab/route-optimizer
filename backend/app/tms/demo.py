"""Deterministischer Demodatensatz für Präsentationen (keine kostenpflichtigen Abfragen).

Der Datensatz ist technisch von Produktivdaten getrennt (``Dataset.source == "demo"``,
nie persistiert) und vollständig konsistent: Aufträge verweisen auf Kunden und Touren,
Touren auf Fahrer, Fahrzeuge und Aufträge; Kennzahlen werden ausschließlich aus diesen
Datensätzen berechnet.

Umfang (bewusst überschaubar): 2 Depots, 7 Kunden, 12 Fahrzeuge, 10 Fahrer, 7 Touren und
rund 40 Aufträge am Demotag sowie eine abgeschlossene Historie über ``history_days`` Tage
(archivierte Aufträge) für Trends und Vorperiodenvergleiche.
"""

from __future__ import annotations

import math
import random
from datetime import date, datetime, time, timedelta

from ..timeplan import LOCAL_TZ
from .config import TmsConfig, load_config
from .dataset import Dataset
from .domain import (
    Absence,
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
    DEMO_DEPOTS,
    DEPOTS,
    FIRST_NAMES,
    LAST_NAMES,
    REGIONS,
    REQUIREMENTS,
    STREETS,
)

__all__ = [
    "Dataset",
    "SIM_DAY_START",
    "build_demo_dataset",
    "local_dt",
    "order_price",
    "retime_open_orders",
    "time_window",
]

# Fahrzeuge je Depot; die ersten fünf haben einen Stammfahrer, das sechste ist Reserve.
VEHICLE_MIX = ["VAN35", "LKW75", "LKW75", "LKW12", "SZM40", "VAN35"]
DRIVERS_PER_DEPOT = 5
LICENSES = {
    "B": ["B"],
    "C1": ["B", "C1"],
    "C": ["B", "C1", "C"],
    "CE": ["B", "C1", "C", "CE"],
}
# Schichtbetrieb rund um die Uhr: Abfahrten je Depot (Ortszeit), gegeneinander versetzt, sodass
# zu jeder Tageszeit mindestens eine Tour unterwegs ist (Nacht-, Früh-, Tages-, Spätschicht).
# Sonntags fahren nur Fahrzeuge bis 7,5 t zulässiger Gesamtmasse (Sonntagsfahrverbot nach
# § 30 Abs. 3 StVO); gesetzliche Feiertage sind nicht berücksichtigt.
TODAY_DEPARTURES = {
    "D-KOE": ["00:00", "06:00", "11:30", "17:30"],
    "D-FRA": ["03:00", "08:30", "14:00", "20:00"],
}
# Schichtdauer ab 30 min vor Abfahrt (Arbeitszeit höchstens 10 h, § 3 ArbZG)
SHIFT_LEAD_MIN = 30
SHIFT_HOURS = 10
TOUR_HOURS = (4.0, 8.5)  # Tourdauer: Lücken vermeiden, Schicht (10 h) einhalten
TOUR_ATTEMPTS = 6
UNPLANNED_ORDERS = 12
# Startzeit der steuerbaren Simulationsuhr (feste Testtage); die Demo läuft sonst in Echtzeit
SIM_DAY_START = time(10, 30)
SMALL_VEHICLE_CLASSES = ("B", "C1")  # bis 7,5 t zGM


def local_dt(day: date, hhmm: str | time) -> datetime:
    t = hhmm if isinstance(hhmm, time) else time.fromisoformat(hhmm)
    return datetime.combine(day, t, tzinfo=LOCAL_TZ)


def time_window(day: date, start: str, end: str) -> tuple[datetime, datetime]:
    """Zeitraum aus HH:MM-Angaben; Ende ≤ Beginn = über Mitternacht (gleich = 24 h)."""
    a, b = local_dt(day, start), local_dt(day, end)
    if b <= a:
        b += timedelta(days=1)
    return a, b


def _floor15(dt: datetime) -> datetime:
    return dt - timedelta(minutes=dt.minute % 15, seconds=dt.second, microseconds=dt.microsecond)


def _ceil15(dt: datetime) -> datetime:
    floored = _floor15(dt)
    return floored if floored == dt else floored + timedelta(minutes=15)


def order_price(customer: Customer, depot: Depot, site: Location, pallets: int, config: TmsConfig):
    """Transportpreis nach Preisliste des Kunden (Straßen-km geschätzt)."""
    road_km = (
        haversine_km(depot.location.lat, depot.location.lng, site.lat, site.lng)
        * config.detour_factor
    )
    price = (
        customer.price_base_eur
        + customer.price_per_km_eur * road_km
        + customer.price_per_pallet_eur * pallets
        + (25 if pallets >= 10 else 0)
    )
    return round(price, 2)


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
        for depot_id in DEMO_DEPOTS:
            name, city, lat, lng, _ = DEPOTS[depot_id]
            out[depot_id] = Depot(
                id=depot_id,
                name=name,
                location=Location(
                    name=name, address=f"Logistikallee 1, {city}", city=city, lat=lat, lng=lng
                ),
                # Umschlag rund um die Uhr (gleiche Zeiten = 24 h geöffnet)
                opening_from="00:00",
                opening_to="00:00",
            )
        return out

    def customers(self) -> dict[str, Customer]:
        out = {}
        k = 0
        for name, segment, depot_id in CUSTOMERS:
            if depot_id not in DEMO_DEPOTS:
                continue
            k += 1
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
            slug = name.split()[0].lower()
            cid = f"C-{k:03d}"
            out[cid] = Customer(
                id=cid,
                name=name,
                segment=segment,
                city=sites[0].city,
                sites=sites,
                depot_id=depot_id,
                contact_name=f"{self.rng.choice(FIRST_NAMES)} {self.rng.choice(LAST_NAMES)}",
                email=f"disposition@{slug}.example",
                phone=f"+49 30 0000 {k:04d}",
                price_base_eur=round(self.rng.uniform(36, 48), 2),
                price_per_km_eur=round(self.rng.uniform(1.05, 1.3), 2),
                price_per_pallet_eur=round(self.rng.uniform(9, 13), 2),
                payment_terms_days=self.rng.choice([14, 30, 30, 45]),
            )
        return out

    def fleet(self) -> tuple[dict[str, Vehicle], dict[str, Driver]]:
        vehicles: dict[str, Vehicle] = {}
        drivers: dict[str, Driver] = {}
        names = [(f, la) for f in FIRST_NAMES for la in LAST_NAMES]
        self.rng.shuffle(names)
        k = 0
        d = 0
        for depot_id in DEMO_DEPOTS:
            prefix = DEPOTS[depot_id][4]
            for slot, code in enumerate(VEHICLE_MIX):
                k += 1
                vt = self.config.vehicle_type(code)
                odometer = self.rng.randint(35_000, 420_000)
                vid = f"V-{k:03d}"
                did = None
                if slot < DRIVERS_PER_DEPOT:
                    d += 1
                    did = f"F-{d:03d}"
                    first, last = names[d]
                    drivers[did] = Driver(
                        id=did,
                        name=f"{first} {last}",
                        phone=f"+49 151 0000 {d:04d}",
                        email=f"{first.lower()}.{last.lower()}@demo-logistik.example",
                        license_classes=LICENSES[vt.license_class],
                        depot_id=depot_id,
                        shift_start="06:00",
                        shift_end="16:00",
                        status=DriverStatus.AVAILABLE,
                        vehicle_id=vid,
                    )
                vehicles[vid] = Vehicle(
                    id=vid,
                    plate=f"{prefix}-TM {100 + k}",
                    type=vt,
                    depot_id=depot_id,
                    odometer_km=odometer,
                    availability=VehicleAvailability.AVAILABLE,
                    maintenance_status="ok",
                    maintenance_due_km=(odometer // 60_000 + 1) * 60_000,
                    maintenance_due_date=self.day + timedelta(days=self.rng.randint(12, 160)),
                    driver_id=did,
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
        requirements = []
        if self.rng.random() < 0.12:
            requirements.append(self.rng.choice(REQUIREMENTS))
        return Order(
            id=number,
            number=number,
            customer_id=customer.id,
            depot_id=depot.id,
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
            price_eur=order_price(customer, depot, site, pallets, self.config),
            status=OrderStatus.NEW,
            created_at=created,
            archived=archived,
            reference=f"PO-{self.rng.randint(100000, 999999)}",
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
        tour = plan.to_tour(
            tour_id,
            number,
            TourStatus.COMPLETED if archived else TourStatus.ASSIGNED,
            depot.id,
            driver.id,
            vehicle.id,
            orders,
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
                pairs = [v for v in vehicles.values() if v.depot_id == depot_id and v.driver_id]
                count = 1 if weekday == 5 else self.rng.randint(3, 4)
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
        for depot_id, depot in depots.items():
            departures = TODAY_DEPARTURES[depot_id]
            crews = self._crews(depot_id, vehicles, drivers)
            for k, ((vehicle, driver), dep) in enumerate(zip(crews, departures, strict=False)):
                number = f"T-{self.day:%y%m%d}-{depot_id[2:]}{k + 1}"
                start = local_dt(self.day, dep)
                shift_from = start - timedelta(minutes=SHIFT_LEAD_MIN)
                driver.shift_start = f"{shift_from:%H:%M}"
                driver.shift_end = f"{shift_from + timedelta(hours=SHIFT_HOURS):%H:%M}"
                tour, tour_orders = self._bounded_tour(
                    number, depot, vehicle, driver, by_depot[depot_id], start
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

    def _bounded_tour(
        self,
        number: str,
        depot: Depot,
        vehicle: Vehicle,
        driver: Driver,
        customers: list[Customer],
        start: datetime,
    ) -> tuple[Tour, list[Order]]:
        """Tour, deren Dauer im Band TOUR_HOURS liegt (Schicht abdecken, Lücken vermeiden).

        Zu kurze Touren erhalten einen Stopp mehr, zu lange einen weniger; nach
        TOUR_ATTEMPTS Versuchen wird die Tour mit der geringsten Abweichung genommen.
        """
        low, high = (timedelta(hours=h) for h in TOUR_HOURS)
        deliveries = self.rng.randint(4, 6)
        seq = self.order_seq
        best: tuple[timedelta, Tour, list[Order], int] | None = None
        for _ in range(TOUR_ATTEMPTS):
            self.order_seq = seq
            tour, orders = self._tour(
                number,
                depot,
                vehicle,
                driver,
                customers,
                start,
                deliveries,
                archived=False,
                time_limit_s=0.05,
            )
            span = tour.planned_end - tour.planned_start
            miss = max(low - span, span - high, timedelta(0))
            if best is None or miss < best[0]:
                best = (miss, tour, orders, self.order_seq)
            if not miss:
                break
            deliveries = max(2, min(9, deliveries + (1 if span < low else -1)))
        assert best is not None
        self.order_seq = best[3]
        return best[1], best[2]

    def _crews(
        self, depot_id: str, vehicles: dict[str, Vehicle], drivers: dict[str, Driver]
    ) -> list[tuple[Vehicle, Driver]]:
        """Fahrzeug und Fahrer je Tour; sonntags nur Fahrzeuge bis 7,5 t (§ 30 Abs. 3 StVO)."""
        sunday = self.day.weekday() == 6
        fleet = [v for v in vehicles.values() if v.depot_id == depot_id]
        if sunday:
            fleet = [v for v in fleet if v.type.license_class in SMALL_VEHICLE_CLASSES]
        else:
            fleet = [v for v in fleet if v.driver_id]
        staff = [d for d in drivers.values() if d.depot_id == depot_id]
        used: set[str] = set()
        crews: list[tuple[Vehicle, Driver]] = []
        for vehicle in fleet:
            fit = [
                d
                for d in staff
                if d.id not in used and vehicle.type.license_class in d.license_classes
            ]
            # bevorzugt der Stammfahrer, sonst der erste Fahrer mit passender Fahrerlaubnis
            driver = next((d for d in fit if d.id == vehicle.driver_id), fit[0] if fit else None)
            if driver is not None:
                used.add(driver.id)
                crews.append((vehicle, driver))
        return crews

    def _assign_scenarios(self, tours: dict[str, Tour]) -> None:
        # Sondersituationen bevorzugt auf Touren, die zur Startzeit der Simulationsuhr laufen
        # (feste Testtage), übrige über den Tag verteilt
        sim_start = local_dt(self.day, SIM_DAY_START)
        ordered = sorted(tours.values(), key=lambda t: t.id)
        self.rng.shuffle(ordered)
        ordered.sort(key=lambda t: not (t.planned_start < sim_start < t.planned_end))
        specials = [
            Scenario(kind="breakdown", event_at_share=0.55),
            Scenario(kind="delay", final_delay_minutes=self.rng.uniform(50, 70)),
            Scenario(kind="gps_lost", event_at_share=0.5, final_delay_minutes=4),
            Scenario(kind="delay", final_delay_minutes=self.rng.uniform(14, 22)),
        ]
        for tour in tours.values():
            tour.scenario = Scenario(final_delay_minutes=self.rng.uniform(0, 6))
        for tour, scenario in zip(ordered, specials, strict=False):
            tour.scenario = scenario

    def _unplanned_orders(
        self,
        depots: dict[str, Depot],
        customers: dict[str, Customer],
        orders: dict[str, Order],
    ) -> None:
        customer_list = list(customers.values())
        created_base = local_dt(self.day, "07:00")
        for k in range(UNPLANNED_ORDERS):
            customer = customer_list[k % len(customer_list)]
            depot = depots[customer.depot_id or DEMO_DEPOTS[0]]
            site = self.rng.choice(customer.sites)
            created = created_base + timedelta(minutes=self.rng.randint(0, 200))
            order = self._order(customer, site, depot, None, self.rng.randint(1, 6), False, created)
            today = 2 <= k < 6
            day = self.day if today else self.day + timedelta(days=1)
            start_h = self.rng.randint(14, 15) if today else self.rng.randint(7, 13)
            order.delivery_window = TimeWindow(
                start=local_dt(day, f"{start_h:02d}:00"),
                end=local_dt(day, f"{start_h + 3:02d}:00"),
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
            if today:
                order.priority = Priority.URGENT if k % 2 == 0 else Priority.HIGH
            order.history = [StatusChange(at=created, status=OrderStatus.NEW)]
            if order.status != OrderStatus.NEW:
                order.history.append(
                    StatusChange(at=created + timedelta(minutes=15), status=order.status)
                )
            orders[order.id] = order


def retime_open_orders(ds: Dataset, now: datetime) -> None:
    """Offene, noch nicht disponierte Aufträge des Tages auf die kommenden Stunden legen.

    Die Demodaten entstehen einmal je Tag; in Echtzeit lägen die Lieferfenster sonst teils
    in der Vergangenheit. Fenster beginnen frühestens 2 h nach ``now`` (3 h breit, im
    Stundenabstand), Abholfenster 4 h bis 1 h davor.
    """
    first = _ceil15(now + timedelta(hours=2))
    pending = sorted(
        (
            o
            for o in ds.orders.values()
            if o.tour_id is None
            and o.status in (OrderStatus.NEW, OrderStatus.OPEN)
            and o.delivery_window is not None
            and o.delivery_window.start.date() == ds.day
        ),
        key=lambda o: o.id,
    )
    for k, order in enumerate(pending):
        start = first + timedelta(hours=k)
        order.delivery_window = TimeWindow(start=start, end=start + timedelta(hours=3))
        order.pickup_window = TimeWindow(
            start=start - timedelta(hours=4), end=start - timedelta(hours=1)
        )


def _by_depot(customers: dict[str, Customer]) -> dict[str, list[Customer]]:
    out: dict[str, list[Customer]] = {d: [] for d in DEMO_DEPOTS}
    for customer in customers.values():
        out[customer.depot_id or DEMO_DEPOTS[0]].append(customer)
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
    # Frankfurt: ein Fahrer im Urlaub, dessen Fahrzeug in der Inspektion
    fra_idle = [d for d in drivers.values() if d.depot_id == "D-FRA" and d.id not in used_drivers]
    if fra_idle:
        absent = fra_idle[0]
        absent.status = DriverStatus.UNAVAILABLE
        absent.absence_reason = "Urlaub"
        absent.absences = [
            Absence(start=day - timedelta(days=2), end=day + timedelta(days=5), reason="Urlaub")
        ]
        if absent.vehicle_id:
            v = vehicles[absent.vehicle_id]
            v.availability = VehicleAvailability.MAINTENANCE
            v.maintenance_status = "Inspektion (geplant)"
            v.maintenance_due_date = day
    cutoff = day - timedelta(days=30)
    for d in drivers.values():
        d.completed_tours_30d = sum(
            1 for t in history if t.driver_id == d.id and t.planned_start.date() >= cutoff
        )
    for v in vehicles.values():
        due = v.maintenance_due_km - v.odometer_km
        if v.availability != VehicleAvailability.MAINTENANCE and due < 2_500:
            v.maintenance_status = f"Wartung fällig in {math.floor(due / 100) * 100} km"

    counters = {f"order-{day:%y%m%d}": b.order_seq}
    for depot_id in depots:
        counters[f"tour-{day:%y%m%d}-{depot_id[2:]}"] = len(TODAY_DEPARTURES[depot_id])
    counters["customer"] = len(customers)
    counters["vehicle"] = len(vehicles)
    counters["driver"] = len(drivers)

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
        counters=counters,
    )
