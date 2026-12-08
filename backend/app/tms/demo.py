"""Deterministischer Demodatensatz für Präsentationen (keine kostenpflichtigen Abfragen).

Der Datensatz ist technisch von Produktivdaten getrennt (``Dataset.source == "demo"``,
nie persistiert) und vollständig konsistent: Aufträge verweisen auf Kunden und Touren,
Touren auf Fahrer, Fahrzeuge und Aufträge; Kennzahlen werden ausschließlich aus diesen
Datensätzen berechnet.

Umfang (bewusst überschaubar): 2 Depots, 7 Kunden, 14 Fahrzeuge, 20 Fahrer (je Depot neun
Schichtfahrer im rollierenden Dienstplan und ein Springer), 12 Touren im Zwei-Stunden-Takt
(zuzüglich der Touren vom Vorabend, die über Mitternacht laufen) und
rund 70 Aufträge am Demotag sowie eine abgeschlossene Historie über ``history_days`` Tage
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
    "MIN_CONCURRENT_TOURS",
    "REST_DAY_REASON",
    "ROSTER",
    "TODAY_DEPARTURES",
    "SIM_DAY_START",
    "build_demo_dataset",
    "local_dt",
    "order_price",
    "retime_open_orders",
    "roster_slot",
    "time_window",
    "touches_sunday_ban",
]

# Fahrzeuge je Depot; die ersten sechs haben einen Stammfahrer, das siebte ist Reserve.
# Überwiegend 7,5-t-Lkw: Sie dürfen auch sonntags fahren und erreichen mit 15 Paletten
# Schichttouren von 6,5–8,5 h (ein Transporter mit 4 Paletten bliebe darunter).
VEHICLE_MIX = ["LKW75", "LKW75", "LKW75", "LKW12", "SZM40", "LKW75", "VAN35"]
STAMM_VEHICLES = 6
# Rollierender Dienstplan je Depot (Zyklus 9 Wochen): Schichtfahrer i arbeitet am Tag n gemäß
# ROSTER[(n + 7 i) mod 63], Ziffer = Abfahrtsslot des Tages (Index in TODAY_DEPARTURES),
# "-" = frei. Das Muster wurde mit CP-SAT (OR-Tools) bestimmt und erfüllt:
#   - jeden Tag ist jeder der sechs Abfahrtsslots genau einmal besetzt, drei Fahrer haben frei;
#   - höchstens fünf Arbeitstage am Stück, freie Tage stets als Block von mindestens zwei Tagen;
#   - innerhalb eines Arbeitsblocks beginnt der Dienst nie früher als am Vortag, die tägliche
#     Ruhezeit beträgt damit mindestens 24 h abzüglich Tourdauer (>= 13,5 h; Art. 8 Abs. 2
#     VO (EG) Nr. 561/2006 verlangt 11 h);
#   - zwischen zwei Arbeitsblöcken liegen mindestens 45 h Ruhe (regelmäßige wöchentliche
#     Ruhezeit, Art. 8 Abs. 6), spätestens nach fünf Arbeitstagen.
# Geprüft in tests/test_tms_realtime.py (Dienstplanregeln) und über die Lenk- und
# Ruhezeitauswertung der simulierten Touren.
ROSTER = "--55555--1133--222--33333---44444--000--4455--11111--2222--0000"
ROSTER_DRIVERS = len(ROSTER) // 7
ROSTER_LICENSE = "CE"  # Schichtfahrer fahren jedes Fahrzeug des Depots
RESERVE_LICENSE = "C"  # Springer (Sicherung der Mindestabdeckung, Urlaubsvertretung)
REST_DAY_REASON = "Ruhetag (Dienstplan)"
# höchste gleichmäßige Verspätung je Tour (Anteil der Tourdauer): 4 h x 1,12 < 4,5 h
MAX_DELAY_SHARE = 0.12
LICENSES = {
    "B": ["B"],
    "C1": ["B", "C1"],
    "C": ["B", "C1", "C"],
    "CE": ["B", "C1", "C", "CE"],
}
# Schichtbetrieb rund um die Uhr: Je Depot fährt alle 4 h eine Tour ab, die Depots sind um 2 h
# versetzt (gemeinsam ein Zwei-Stunden-Takt). Die Fahrer je Abfahrt bestimmt ROSTER.
# Bei einer Tourdauer von mindestens 6,5 h sind damit zu jeder Zeit mindestens drei Touren
# unterwegs (die drei jüngsten Abfahrten liegen höchstens 6 h zurück), meist vier. Touren vom
# Vorabend, die über Mitternacht laufen, gehören zum Datensatz des Tages.
# Sonntags fahren nur Fahrzeuge bis 7,5 t zulässiger Gesamtmasse (Sonntagsfahrverbot nach
# § 30 Abs. 3 StVO, 0–22 Uhr); gesetzliche Feiertage sind nicht berücksichtigt.
TODAY_DEPARTURES = {
    "D-KOE": ["00:00", "04:00", "08:00", "12:00", "16:00", "20:00"],
    "D-FRA": ["02:00", "06:00", "10:00", "14:00", "18:00", "22:00"],
}
MIN_CONCURRENT_TOURS = 3
# Wendezeit eines Fahrzeugs zwischen zwei Touren (inkl. Puffer für Verspätungen)
VEHICLE_TURNAROUND = timedelta(hours=2)
# Schichtdauer ab 30 min vor Abfahrt (Arbeitszeit höchstens 10 h, § 3 ArbZG)
SHIFT_LEAD_MIN = 30
SHIFT_HOURS = 10
TOUR_HOURS = (6.5, 8.5)  # Tourdauer: ≥ 3 Touren gleichzeitig, Schicht (10 h) einhalten
TOUR_ATTEMPTS = 8
UNPLANNED_ORDERS = 12
# Startzeit der steuerbaren Simulationsuhr (feste Testtage); die Demo läuft sonst in Echtzeit
SIM_DAY_START = time(10, 30)
SMALL_VEHICLE_CLASSES = ("B", "C1")  # bis 7,5 t zGM


def roster_slot(index: int, day: date) -> int | None:
    """Abfahrtsslot des Schichtfahrers ``index`` am Tag ``day`` (None = frei)."""
    c = ROSTER[(day.toordinal() + 7 * index) % len(ROSTER)]
    return None if c == "-" else int(c)


def _staff(drivers: dict[str, Driver], depot_id: str) -> tuple[list[Driver], list[Driver]]:
    """Schichtfahrer (Dienstplan-Reihenfolge) und Springer eines Depots."""
    team = sorted((d for d in drivers.values() if d.depot_id == depot_id), key=lambda d: d.id)
    return team[:ROSTER_DRIVERS], team[ROSTER_DRIVERS:]


def _on_duty(drivers: dict[str, Driver], depot_id: str, slot: int, day: date) -> Driver:
    roster, _ = _staff(drivers, depot_id)
    return next(d for i, d in enumerate(roster) if roster_slot(i, day) == slot)


def _capped(tour: Tour, scenario: Scenario) -> Scenario:
    """Verspätung begrenzen: Die Simulation dehnt die Tour gleichmäßig; geplante Lenkblöcke
    (höchstens PLAN_DRIVE_LIMIT_MINUTES) bleiben so unter 4,5 h (Art. 7 VO (EG) Nr. 561/2006)."""
    span = (tour.planned_end - tour.planned_start).total_seconds() / 60
    cap = MAX_DELAY_SHARE * span
    if scenario.final_delay_minutes > cap:
        scenario.final_delay_minutes = cap
    return scenario


def _rest_days(index: int, first: date, last: date) -> list[Absence]:
    """Freie Tage des Schichtfahrers ``index`` im Zeitraum, zu Blöcken zusammengefasst."""
    out: list[Absence] = []
    day = first
    while day <= last:
        if roster_slot(index, day) is None:
            if out and out[-1].end == day - timedelta(days=1):
                out[-1].end = day
            else:
                out.append(Absence(start=day, end=day, reason=REST_DAY_REASON))
        day += timedelta(days=1)
    return out


def local_dt(day: date, hhmm: str | time) -> datetime:
    t = hhmm if isinstance(hhmm, time) else time.fromisoformat(hhmm)
    return datetime.combine(day, t, tzinfo=LOCAL_TZ)


def time_window(day: date, start: str, end: str) -> tuple[datetime, datetime]:
    """Zeitraum aus HH:MM-Angaben; Ende ≤ Beginn = über Mitternacht (gleich = 24 h)."""
    a, b = local_dt(day, start), local_dt(day, end)
    if b <= a:
        b += timedelta(days=1)
    return a, b


def touches_sunday_ban(start: datetime, end: datetime) -> bool:
    """Überschneidet [start, end) das Sonntagsfahrverbot (sonntags 0–22 Uhr)?"""
    day = start.date()
    while day <= end.date():
        if day.weekday() == 6 and start < local_dt(day, "22:00") and end > local_dt(day, "00:00"):
            return True
        day += timedelta(days=1)
    return False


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

        def driver(depot_id: str, license_class: str, vehicle_id: str | None) -> str:
            nonlocal d
            d += 1
            did = f"F-{d:03d}"
            first, last = names[d]
            drivers[did] = Driver(
                id=did,
                name=f"{first} {last}",
                phone=f"+49 151 0000 {d:04d}",
                email=f"{first.lower()}.{last.lower()}@demo-logistik.example",
                license_classes=LICENSES[license_class],
                depot_id=depot_id,
                shift_start="06:00",
                shift_end="16:00",
                status=DriverStatus.AVAILABLE,
                vehicle_id=vehicle_id,
            )
            return did

        for depot_id in DEMO_DEPOTS:
            prefix = DEPOTS[depot_id][4]
            for slot, code in enumerate(VEHICLE_MIX):
                k += 1
                vt = self.config.vehicle_type(code)
                odometer = self.rng.randint(35_000, 420_000)
                vid = f"V-{k:03d}"
                did = driver(depot_id, ROSTER_LICENSE, vid) if slot < STAMM_VEHICLES else None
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
            # weitere Schichtfahrer ohne Stammfahrzeug, danach der Springer
            for _ in range(ROSTER_DRIVERS - STAMM_VEHICLES):
                driver(depot_id, ROSTER_LICENSE, None)
            driver(depot_id, RESERVE_LICENSE, None)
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
                # Ausschnitt des Dienstplans: Abfahrten, die vor Mitternacht enden (die übrigen
                # Touren des Vortags führt der Tagesdatensatz als Übernacht-Touren)
                departures = [
                    k
                    for k, dep in enumerate(TODAY_DEPARTURES[depot_id])
                    if local_dt(day, dep) + timedelta(hours=TOUR_HOURS[1])
                    <= local_dt(day + timedelta(days=1), "00:00")
                ]
                count = 1 if weekday == 5 else self.rng.randint(3, 4)
                fleet = [v for v in vehicles.values() if v.depot_id == depot_id]
                used: set[str] = set()
                for k in sorted(self.rng.sample(departures, min(count, len(departures)))):
                    driver = _on_duty(drivers, depot_id, k, day)
                    # Stammfahrzeug, sonst die Reserve, sonst ein freies Fahrzeug des Depots
                    vehicle = min(
                        (v for v in fleet if v.id not in used),
                        key=lambda v: (v.id != driver.vehicle_id, v.driver_id is not None, v.id),
                    )
                    used.add(vehicle.id)
                    start = local_dt(day, TODAY_DEPARTURES[depot_id][k])
                    number = f"T-{day:%y%m%d}-{depot_id[2:]}{k + 1}"
                    tour, orders = self._tour(
                        number,
                        depot,
                        vehicle,
                        driver,
                        by_depot[depot_id],
                        start,
                        self.rng.randint(2, 4),
                        archived=True,
                        time_limit_s=0.003,
                    )
                    tour.scenario = _capped(tour, self._random_scenario())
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
        prev = self.day - timedelta(days=1)
        midnight = local_dt(self.day, "00:00")
        # Abfahrten des Tages und des Vorabends (letztere nur, wenn sie über Mitternacht laufen)
        plan = sorted(
            (local_dt(day, dep), depot_id, k, day)
            for depot_id in depots
            for k, dep in enumerate(TODAY_DEPARTURES[depot_id])
            for day in (prev, self.day)
        )
        busy: dict[str, list[tuple[datetime, datetime]]] = {}
        for start, depot_id, k, day in plan:
            if start + timedelta(hours=TOUR_HOURS[1]) <= midnight:
                continue
            depot = depots[depot_id]
            driver = _on_duty(drivers, depot_id, k, day)
            shift_from = start - timedelta(minutes=SHIFT_LEAD_MIN)
            driver.shift_start = f"{shift_from:%H:%M}"
            driver.shift_end = f"{shift_from + timedelta(hours=SHIFT_HOURS):%H:%M}"
            vehicle = self._vehicle_for(driver, depot_id, start, vehicles, busy)
            number = f"T-{day:%y%m%d}-{depot_id[2:]}{k + 1}"
            seq = self.order_seq
            tour, tour_orders = self._bounded_tour(
                number, depot, vehicle, driver, by_depot[depot_id], start
            )
            if tour.planned_end <= midnight:
                self.order_seq = seq  # Tour des Vorabends bereits beendet: verwerfen
                continue
            busy.setdefault(vehicle.id, []).append(
                (tour.planned_start, tour.planned_end + VEHICLE_TURNAROUND)
            )
            tours[tour.id] = tour
            for o in tour_orders:
                o.status = OrderStatus.ASSIGNED
                o.history = [
                    StatusChange(at=o.created_at, status=OrderStatus.NEW),
                    StatusChange(at=o.created_at + timedelta(minutes=20), status=OrderStatus.OPEN),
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
                StatusChange(at=tour.planned_start - timedelta(hours=14), status=TourStatus.DRAFT),
                StatusChange(
                    at=tour.planned_start - timedelta(hours=13), status=TourStatus.RELEASED
                ),
                StatusChange(
                    at=tour.planned_start - timedelta(hours=12), status=TourStatus.ASSIGNED
                ),
            ]
        self._fill_gaps(depots, by_depot, vehicles, drivers, tours, orders, busy)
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

    def _fill_gaps(
        self,
        depots: dict[str, Depot],
        by_depot: dict[str, list[Customer]],
        vehicles: dict[str, Vehicle],
        drivers: dict[str, Driver],
        tours: dict[str, Tour],
        orders: dict[str, Order],
        busy: dict[str, list[tuple[datetime, datetime]]],
    ) -> None:
        """Sicherung: Fällt die Zahl laufender Touren unter MIN_CONCURRENT_TOURS (zu kurze Tour),
        übernimmt ein Springer ab diesem Zeitpunkt eine Zusatztour."""
        springers = [d for depot_id in depots for d in _staff(drivers, depot_id)[1]]
        day_end = local_dt(self.day + timedelta(days=1), "00:00")
        t = local_dt(self.day, "00:00")
        while t < day_end and springers:
            running = sum(1 for x in tours.values() if x.planned_start <= t < x.planned_end)
            if running >= MIN_CONCURRENT_TOURS:
                t += timedelta(minutes=5)
                continue
            driver = springers.pop(0)
            depot = depots[driver.depot_id]
            start = _floor15(t)
            shift_from = start - timedelta(minutes=SHIFT_LEAD_MIN)
            driver.shift_start = f"{shift_from:%H:%M}"
            driver.shift_end = f"{shift_from + timedelta(hours=SHIFT_HOURS):%H:%M}"
            try:
                vehicle = self._vehicle_for(driver, depot.id, start, vehicles, busy)
            except RuntimeError:
                continue
            prefix = f"T-{self.day:%y%m%d}-{depot.id[2:]}"
            k = sum(1 for x in tours.values() if x.number.startswith(prefix)) + 1
            tour, tour_orders = self._bounded_tour(
                f"{prefix}{k}", depot, vehicle, driver, by_depot[depot.id], start
            )
            busy.setdefault(vehicle.id, []).append(
                (tour.planned_start, tour.planned_end + VEHICLE_TURNAROUND)
            )
            tours[tour.id] = tour
            for o in tour_orders:
                o.status = OrderStatus.ASSIGNED
                o.history = [StatusChange(at=o.created_at, status=OrderStatus.NEW)]
                orders[o.id] = o
            vehicles[vehicle.id].availability = VehicleAvailability.IN_USE

    def _vehicle_for(
        self,
        driver: Driver,
        depot_id: str,
        start: datetime,
        vehicles: dict[str, Vehicle],
        busy: dict[str, list[tuple[datetime, datetime]]],
    ) -> Vehicle:
        """Freies Fahrzeug passend zur Fahrerlaubnis; bevorzugt das Stammfahrzeug.

        Berührt die Tour (einschließlich Wendezeit) das Sonntagsfahrverbot, kommen nur
        Fahrzeuge bis 7,5 t in Frage (§ 30 Abs. 3 StVO).
        """
        until = start + timedelta(hours=TOUR_HOURS[1]) + VEHICLE_TURNAROUND
        small_only = touches_sunday_ban(start, until)

        def usable(v: Vehicle) -> bool:
            return (
                v.depot_id == depot_id
                and v.type.license_class in driver.license_classes
                and (not small_only or v.type.license_class in SMALL_VEHICLE_CLASSES)
                and all(b_end <= start or b_start >= until for b_start, b_end in busy.get(v.id, []))
            )

        fleet = sorted(
            (v for v in vehicles.values() if usable(v)),
            # Stammfahrzeug, sonst das größte freie Fahrzeug (lange Schichttour), Reserve bevorzugt
            key=lambda v: (
                v.id != driver.vehicle_id,
                -v.type.pallets,
                v.driver_id is not None,
                v.id,
            ),
        )
        if not fleet:
            raise RuntimeError(f"Kein freies Fahrzeug für {driver.id} ab {start:%d.%m. %H:%M}")
        return fleet[0]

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
            tour.scenario = _capped(tour, scenario)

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
    for depot_id in depots:
        roster, springers = _staff(drivers, depot_id)
        # freie Tage des Dienstplans als Abwesenheit (keine Einplanung, keine Ersatzvorschläge)
        for i, d in enumerate(roster):
            d.absences = _rest_days(i, day - timedelta(days=7), day + timedelta(days=14))
        # Frankfurt: der Springer im Urlaub
        if depot_id == "D-FRA":
            for absent in (x for x in springers if x.id not in used_drivers):
                absent.status = DriverStatus.UNAVAILABLE
                absent.absence_reason = "Urlaub"
                absent.absences = [
                    Absence(
                        start=day - timedelta(days=2), end=day + timedelta(days=5), reason="Urlaub"
                    )
                ]
    # Frankfurt: ein heute ungenutztes Fahrzeug in der Inspektion
    used_vehicles = {t.vehicle_id for t in tours.values()}
    fra_free = [v for v in vehicles.values() if v.depot_id == "D-FRA" and v.id not in used_vehicles]
    if fra_free:
        v = fra_free[-1]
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
        prefix = f"T-{day:%y%m%d}-{depot_id[2:]}"
        counters[f"tour-{day:%y%m%d}-{depot_id[2:]}"] = sum(
            1 for t in tours.values() if t.number.startswith(prefix)
        )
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
