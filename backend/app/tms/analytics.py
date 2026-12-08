"""Kennzahlen (KPIs) und Finanzauswertung – ausschließlich aus den Datensätzen berechnet.

Definitionen (Formeln auch in ARCHITECTURE.md, Abschnitt 6 „Kennzahlen“):

- Termintreue (OTD) = pünktliche Zustellungen / Zustellungen im Zeitraum * 100;
  pünktlich: Ankunft spätestens am Ende des harten Lieferzeitfensters.
- Transportkosten = Kraftstoff + Personal + Maut + Fahrzeugkosten (Ist-Schätzung bzw.
  Prognose für laufende und Plan für nicht gestartete Touren).
- Kosten je km = Transportkosten / gefahrene km.
- Auslastung je Tour = max(Gewicht / Nutzlast, Paletten / Palettenstellplätze) * 100;
  Fahrzeugauslastung = arithmetisches Mittel über die Touren.
- Eingesparte km bzw. Kosten = Referenzplanung (Eingangsreihenfolge) - optimierte Planung
  (prognostizierte Einsparung, nicht gemessen).
- Deckungsbeitrag = Umsatz (Transportpreise) - Transportkosten (variable und tourbezogene
  Fixkosten; ohne Gemeinkosten).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from ..timeplan import LOCAL_TZ
from .dataset import Dataset
from .domain import CostBreakdown, LiveState, OrderStatus, Tour, TourStatus
from .execution import evaluate_tour
from .live import TourLive, effective_order_status
from .runtime import Snapshot


def evaluate_cached(snapshot: Snapshot, tour: Tour) -> TourLive:
    """Auswertung vergangener Touren zwischenspeichern (unverändert, solange rev gleich)."""
    ds = snapshot.dataset
    if tour.service_date >= ds.day:
        return evaluate_tour(tour, snapshot.now, snapshot.config)
    key = (tour.id, tour.rev, ds.day, id(snapshot.config))
    cached = ds.eval_cache.get(key)
    if cached is None:
        cached = evaluate_tour(tour, snapshot.now, snapshot.config)
        ds.eval_cache[key] = cached
    return cached


def history_lives(snapshot: Snapshot, days: int | None = None) -> dict[str, TourLive]:
    """Touren vor dem Betriebstag (abgeschlossen bzw. nachträglich gemeldet)."""
    ds = snapshot.dataset
    first = ds.day - timedelta(days=days or snapshot.config.history_days)
    return {
        t.id: evaluate_cached(snapshot, t)
        for t in ds.all_tours()
        if first <= t.service_date < ds.day and t.status != TourStatus.CANCELLED
    }


def today_lives(snapshot: Snapshot) -> dict[str, TourLive]:
    ds = snapshot.dataset
    return {
        t.id: evaluate_tour(t, snapshot.now, snapshot.config)
        for t in sorted(ds.tours_on(ds.day), key=lambda t: (t.planned_start, t.id))
    }


def active_lives(snapshot: Snapshot) -> dict[str, TourLive]:
    """Lagebild des Tages einschließlich Übernacht-Touren vom Vorabend (Live-Karte, Meldungen,
    Ressourcen); Tageskennzahlen beruhen weiterhin auf today_lives (Einsatzdatum)."""
    ds = snapshot.dataset
    return {
        t.id: evaluate_tour(t, snapshot.now, snapshot.config)
        for t in sorted(ds.tours_active_on(ds.day), key=lambda t: (t.planned_start, t.id))
    }


def utilization(tour: Tour, dataset: Dataset) -> float:
    if tour.vehicle_id is None:
        return 0.0
    vt = dataset.vehicles[tour.vehicle_id].type
    return max(tour.load_weight_kg / vt.payload_kg, tour.load_pallets / vt.pallets) * 100


@dataclass
class DayStats:
    day: date
    tours: int = 0
    vehicles: int = 0
    km: float = 0.0
    planned_cost: float = 0.0
    cost: float = 0.0
    fuel: float = 0.0
    labor: float = 0.0
    toll: float = 0.0
    vehicle: float = 0.0
    revenue: float = 0.0
    deliveries: int = 0
    on_time: int = 0
    saved_km: float = 0.0
    saved_cost: float = 0.0
    saved_minutes: float = 0.0
    utilization_sum: float = 0.0
    delay_sum: float = 0.0
    critical: int = 0
    orders: int = 0
    fuel_liters: float = 0.0
    forecast: bool = False
    _vehicles: set[str] = field(default_factory=set)

    @property
    def otd(self) -> float | None:
        return self.on_time / self.deliveries * 100 if self.deliveries else None

    @property
    def cost_per_km(self) -> float | None:
        return self.cost / self.km if self.km else None

    @property
    def utilization(self) -> float | None:
        return self.utilization_sum / self.tours if self.tours else None

    def add(self, live: TourLive, dataset: Dataset, cost: CostBreakdown, km: float) -> None:
        t = live.tour
        self.tours += 1
        if t.vehicle_id:
            self._vehicles.add(t.vehicle_id)
            self.vehicles = len(self._vehicles)
        self.km += km
        self.planned_cost += t.planned_cost.total_eur
        self.cost += cost.total_eur
        self.fuel += cost.fuel_eur
        self.labor += cost.labor_eur
        self.toll += cost.toll_eur
        self.vehicle += cost.vehicle_eur
        self.revenue += t.revenue_eur
        self.saved_km += t.reference_distance_km - t.distance_km
        self.saved_cost += t.reference_cost.total_eur - t.planned_cost.total_eur
        self.saved_minutes += t.reference_drive_minutes - t.drive_minutes
        self.utilization_sum += utilization(t, dataset)
        self.delay_sum += live.delay_minutes
        self.orders += sum(1 for s in t.stops if s.kind == "delivery")
        if t.vehicle_id:
            vt = dataset.vehicles[t.vehicle_id].type
            self.fuel_liters += km * vt.consumption_l_per_100km / 100
        if live.state == LiveState.CRITICAL or live.window_violations:
            self.critical += 1
        for s in live.stops:
            if s.kind == "delivery" and s.state == "done":
                self.deliveries += 1
                self.on_time += 1 if s.window_state != "late" else 0


def _tour_cost(live: TourLive) -> tuple[CostBreakdown, float]:
    """Kosten und km einer Tour: Ist-Schätzung (gestartet) bzw. Plan (nicht gestartet)."""
    if live.phase == "planned":
        return live.tour.planned_cost, live.tour.distance_km
    km = live.tour.distance_km * (
        live.estimated_cost.fuel_eur / live.tour.planned_cost.fuel_eur
        if live.tour.planned_cost.fuel_eur
        else 1.0
    )
    return live.estimated_cost, km


def daily_stats(snapshot: Snapshot, days: int | None = None) -> dict[date, DayStats]:
    ds = snapshot.dataset
    span = days or snapshot.config.history_days
    out: dict[date, DayStats] = {}
    for d in range(span, -1, -1):
        day = ds.day - timedelta(days=d)
        out[day] = DayStats(day)
    for live in history_lives(snapshot, span).values():
        day = live.tour.service_date
        if day in out and live.phase != "planned":
            cost, km = _tour_cost(live)
            out[day].add(live, ds, cost, km)
    today = out[ds.day]
    today.forecast = True
    for live in today_lives(snapshot).values():
        if live.tour.status in (TourStatus.CANCELLED, TourStatus.DRAFT):
            continue
        cost, km = _tour_cost(live)
        today.add(live, ds, cost, km)
    return out


def _previous_operating_day(stats: dict[date, DayStats], day: date) -> DayStats | None:
    for d in sorted(stats, reverse=True):
        if d < day and stats[d].tours > 0:
            return stats[d]
    return None


def _spark(stats: dict[date, DayStats], fn, days: int = 14) -> list[float | None]:  # noqa: ANN001
    keys = sorted(stats)[-days:]
    values = []
    for k in keys:
        s = stats[k]
        values.append(None if s.tours == 0 and not s.forecast else fn(s))
    return values


def _delta(current: float | None, previous: float | None) -> dict[str, float] | None:
    if current is None or previous is None:
        return None
    absolute = current - previous
    relative = (absolute / previous * 100) if previous else None
    return {
        "absolute": round(absolute, 2),
        "relative": None if relative is None else round(relative, 1),
    }


def _kpi(
    id_: str,
    value: float | None,
    unit: str,
    *,
    status: str = "neutral",
    delta: dict[str, float] | None = None,
    higher_is_better: bool | None = None,
    target: float | None = None,
    plan: float | None = None,
    spark: list[float | None] | None = None,
    context: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "id": id_,
        "value": None if value is None else round(value, 2),
        "unit": unit,
        "status": status,
        "delta": delta,
        "higher_is_better": higher_is_better,
        "target": target,
        "plan": None if plan is None else round(plan, 2),
        "sparkline": spark or [],
        "context": context or {},
    }


def compute_kpis(
    snapshot: Snapshot, lives: dict[str, TourLive], stats: dict[date, DayStats]
) -> list[dict[str, object]]:
    ds, cfg, now = snapshot.dataset, snapshot.config, snapshot.now
    today = stats[ds.day]
    prev = _previous_operating_day(stats, ds.day)

    active = [lv for lv in lives.values() if lv.phase in ("in_progress", "aborted")]
    planned = [
        lv
        for lv in lives.values()
        if lv.phase == "planned" and lv.tour.status != TourStatus.CANCELLED
    ]
    completed = [lv for lv in lives.values() if lv.phase == "completed"]
    busy_drivers = {
        lv.tour.driver_id
        for lv in lives.values()
        if lv.phase not in ("completed",) and lv.tour.status != TourStatus.CANCELLED
    }
    active_drivers = [d for d in ds.drivers.values() if d.active]
    available_drivers = [
        d
        for d in active_drivers
        if d.id not in busy_drivers
        and d.status.value == "available"
        and d.absence_on(ds.day) is None
    ]
    order_status = effective_order_statuses(ds, lives)
    open_orders = [
        o for o in ds.orders.values() if order_status[o.id] in (OrderStatus.NEW, OrderStatus.OPEN)
    ]
    urgent_open = [o for o in open_orders if o.priority.value == "urgent"]
    finished = (OrderStatus.DELIVERED, OrderStatus.CANCELLED)
    due_today = [
        o
        for o in ds.orders.values()
        if o.delivery_window.end.astimezone(LOCAL_TZ).date() == ds.day
        and order_status[o.id] not in finished
    ]
    overdue = [
        o
        for o in ds.orders.values()
        if order_status[o.id] == OrderStatus.DELAYED
        or (order_status[o.id] not in finished and o.delivery_window.end < now)
    ]
    critical = [lv for lv in active if lv.state == LiveState.CRITICAL]
    otd = today.otd
    otd_status = (
        "neutral"
        if otd is None
        else "good"
        if otd >= cfg.otd_target_percent
        else "warning"
        if otd >= cfg.otd_target_percent - 10
        else "critical"
    )
    cost_dev = (
        (today.cost - today.planned_cost) / today.planned_cost * 100 if today.planned_cost else 0
    )
    util = today.utilization

    return [
        _kpi(
            "active_vehicles",
            len(active),
            "count",
            spark=_spark(stats, lambda s: s.vehicles),
            context={
                "fleet": sum(1 for v in ds.vehicles.values() if v.active),
                "planned": len(planned),
                "completed": len(completed),
            },
        ),
        _kpi(
            "available_drivers",
            len(available_drivers),
            "count",
            status="warning" if len(available_drivers) < 3 else "neutral",
            context={
                "total": len(active_drivers),
                "absent": sum(
                    1
                    for d in active_drivers
                    if d.status.value != "available" or d.absence_on(ds.day) is not None
                ),
            },
        ),
        _kpi(
            "open_orders",
            len(open_orders),
            "count",
            status="warning" if urgent_open else "neutral",
            context={"urgent": len(urgent_open)},
        ),
        _kpi(
            "active_tours",
            len(active),
            "count",
            context={"planned": len(planned), "completed": len(completed), "total": len(lives)},
        ),
        _kpi("due_today", len(due_today), "count"),
        _kpi(
            "overdue_orders",
            len(overdue),
            "count",
            status="critical" if overdue else "good",
            higher_is_better=False,
        ),
        _kpi(
            "on_time_delivery",
            otd,
            "percent",
            status=otd_status,
            delta=_delta(otd, prev.otd if prev else None),
            higher_is_better=True,
            target=cfg.otd_target_percent,
            spark=_spark(stats, lambda s: s.otd),
            context={"deliveries": today.deliveries, "on_time": today.on_time},
        ),
        _kpi(
            "transport_cost",
            today.cost,
            "eur",
            status="warning" if cost_dev > 5 else "neutral",
            delta=_delta(today.cost, prev.cost if prev else None),
            higher_is_better=False,
            plan=today.planned_cost,
            spark=_spark(stats, lambda s: s.cost),
            context={"deviation_percent": round(cost_dev, 1), "forecast": True},
        ),
        _kpi(
            "cost_per_km",
            today.cost_per_km,
            "eur_per_km",
            delta=_delta(today.cost_per_km, prev.cost_per_km if prev else None),
            higher_is_better=False,
            spark=_spark(stats, lambda s: s.cost_per_km),
        ),
        _kpi(
            "utilization",
            util,
            "percent",
            status="neutral"
            if util is None
            else "good"
            if util >= cfg.utilization_target_percent
            else "warning",
            delta=_delta(util, prev.utilization if prev else None),
            higher_is_better=True,
            target=cfg.utilization_target_percent,
            spark=_spark(stats, lambda s: s.utilization),
        ),
        _kpi(
            "saved_km",
            today.saved_km,
            "km",
            delta=_delta(today.saved_km, prev.saved_km if prev else None),
            higher_is_better=True,
            spark=_spark(stats, lambda s: s.saved_km),
            context={"kind": "forecast"},
        ),
        _kpi(
            "saved_cost",
            today.saved_cost,
            "eur",
            delta=_delta(today.saved_cost, prev.saved_cost if prev else None),
            higher_is_better=True,
            spark=_spark(stats, lambda s: s.saved_cost),
            context={"kind": "forecast"},
        ),
        _kpi(
            "critical_tours",
            len(critical),
            "count",
            status="critical" if critical else "good",
            higher_is_better=False,
            spark=_spark(stats, lambda s: s.critical),
            context={"tour_ids": [lv.tour.id for lv in critical]},
        ),
    ]


def effective_order_statuses(ds: Dataset, lives: dict[str, TourLive]) -> dict[str, OrderStatus]:
    out: dict[str, OrderStatus] = {}
    stop_by_order = {s.order_id: (lv, s) for lv in lives.values() for s in lv.stops if s.order_id}
    for order in ds.orders.values():
        lv, stop = stop_by_order.get(order.id, (None, None))
        out[order.id] = effective_order_status(order.status, stop, lv)
    return out


PERIODS = ("today", "yesterday", "week", "month", "custom")


def period_range(period: str, day: date, start: date | None, end: date | None) -> tuple[date, date]:
    if period == "today":
        return day, day
    if period == "yesterday":
        return day - timedelta(days=1), day - timedelta(days=1)
    if period == "week":
        return day - timedelta(days=day.weekday()), day
    if period == "month":
        return day.replace(day=1), day
    if start is None or end is None:
        raise ValueError("Für einen individuellen Zeitraum sind Beginn und Ende erforderlich")
    if start > end:
        raise ValueError("Beginn muss vor dem Ende liegen")
    return start, min(end, day)


def finance(
    snapshot: Snapshot, stats: dict[date, DayStats], start: date, end: date
) -> dict[str, object]:
    days = [s for d, s in sorted(stats.items()) if start <= d <= end]
    total = DayStats(start)
    for s in days:
        for name in (
            "tours",
            "km",
            "planned_cost",
            "cost",
            "fuel",
            "labor",
            "toll",
            "vehicle",
            "revenue",
            "orders",
            "saved_cost",
            "fuel_liters",
        ):
            setattr(total, name, getattr(total, name) + getattr(s, name))
    margin = total.revenue - total.cost
    available_from = min(stats)
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "data_available_from": available_from.isoformat(),
        "incomplete": start < available_from,
        "includes_forecast": any(s.forecast for s in days),
        "tours": total.tours,
        "orders": total.orders,
        "km": round(total.km, 1),
        "fuel_liters": round(total.fuel_liters, 1),
        "co2_kg": round(total.fuel_liters * snapshot.config.co2_kg_per_l_diesel, 1),
        "costs": {
            "fuel": round(total.fuel, 2),
            "labor": round(total.labor, 2),
            "toll": round(total.toll, 2),
            "vehicle": round(total.vehicle, 2),
            "total": round(total.cost, 2),
            "planned_total": round(total.planned_cost, 2),
        },
        "revenue": round(total.revenue, 2),
        "contribution_margin": round(margin, 2),
        "margin_percent": round(margin / total.revenue * 100, 1) if total.revenue else None,
        "cost_per_km": round(total.cost / total.km, 3) if total.km else None,
        "cost_per_order": round(total.cost / total.orders, 2) if total.orders else None,
        "series": [
            {
                "date": s.day.isoformat(),
                "cost": round(s.cost, 2),
                "revenue": round(s.revenue, 2),
                "forecast": s.forecast,
            }
            for s in days
        ],
    }


def now_iso(dt: datetime) -> str:
    return dt.isoformat()


# --------------------------------------------------------------------------- Zeitraumanalyse


@dataclass
class _Group:
    key: str
    label: str
    tours: int = 0
    deliveries: int = 0
    on_time: int = 0
    km: float = 0.0
    cost: float = 0.0
    revenue: float = 0.0
    utilization_sum: float = 0.0
    delay_sum: float = 0.0
    pallets: int = 0

    def view(self) -> dict[str, object]:
        margin = self.revenue - self.cost
        return {
            "key": self.key,
            "label": self.label,
            "tours": self.tours,
            "deliveries": self.deliveries,
            "otd": round(self.on_time / self.deliveries * 100, 1) if self.deliveries else None,
            "km": round(self.km, 1),
            "cost": round(self.cost, 2),
            "revenue": round(self.revenue, 2),
            "margin": round(margin, 2),
            "margin_percent": round(margin / self.revenue * 100, 1) if self.revenue else None,
            "cost_per_km": round(self.cost / self.km, 3) if self.km else None,
            "utilization": round(self.utilization_sum / self.tours, 1) if self.tours else None,
            "avg_delay": round(self.delay_sum / self.tours, 1) if self.tours else None,
            "pallets": self.pallets,
        }


def period_analytics(snapshot: Snapshot, first: date, last: date) -> dict[str, object]:
    """Auswertung je Depot, Fahrer, Fahrzeugtyp und Kunde.

    Kundenkosten: Tourkosten verursachungsnah nach Palettenkilometern (Paletten x
    Straßen-km Depot -> Lieferort) auf die Aufträge der Tour geschlüsselt (Näherung,
    vgl. Kostenträgerrechnung; [Quelle erforderlich] für die gewählte Schlüsselung).
    """
    from .geo import haversine_km

    ds = snapshot.dataset
    span = max(0, (ds.day - first).days)
    lives = {**history_lives(snapshot, span or 1), **today_lives(snapshot)}
    groups: dict[str, dict[str, _Group]] = {
        "depot": {},
        "driver": {},
        "vehicle_type": {},
        "customer": {},
    }
    late: list[dict[str, object]] = []

    def grp(kind: str, key: str, label: str) -> _Group:
        bucket = groups[kind]
        if key not in bucket:
            bucket[key] = _Group(key, label)
        return bucket[key]

    for live in lives.values():
        t = live.tour
        if not first <= t.service_date <= last or t.status in (
            TourStatus.CANCELLED,
            TourStatus.DRAFT,
        ):
            continue
        if live.phase == "planned" and t.service_date < ds.day:
            continue
        cost, km = _tour_cost(live)
        depot = ds.depots.get(t.depot_id)
        driver = ds.drivers.get(t.driver_id or "")
        vehicle = ds.vehicles.get(t.vehicle_id or "")
        keys = [
            ("depot", t.depot_id, depot.name if depot else t.depot_id),
            ("driver", t.driver_id or "–", driver.name if driver else (t.driver_id or "–")),
            (
                "vehicle_type",
                vehicle.type.code if vehicle else "–",
                vehicle.type.label if vehicle else "–",
            ),
        ]
        done = [s for s in live.stops if s.kind == "delivery" and s.state == "done"]
        on_time = sum(1 for s in done if s.window_state != "late")
        util = utilization(t, ds)
        for kind, key, label in keys:
            g = grp(kind, key, label)
            g.tours += 1
            g.deliveries += len(done)
            g.on_time += on_time
            g.km += km
            g.cost += cost.total_eur
            g.revenue += t.revenue_eur
            g.utilization_sum += util
            g.delay_sum += live.delay_minutes
            g.pallets += t.load_pallets
        # Kunden: Kosten nach Palettenkilometern geschlüsselt
        stop_by_order = {s.order_id: s for s in live.stops if s.order_id}
        orders = [ds.find_order(s.order_id) for s in t.stops if s.order_id]
        orders = [o for o in orders if o is not None]
        start = t.stops[0].location
        weights = {
            o.id: max(1, o.pallets)
            * max(1.0, haversine_km(start.lat, start.lng, o.delivery.lat, o.delivery.lng))
            for o in orders
        }
        total_w = sum(weights.values()) or 1.0
        for o in orders:
            customer = ds.customers.get(o.customer_id)
            g = grp("customer", o.customer_id, customer.name if customer else o.customer_id)
            g.cost += cost.total_eur * weights[o.id] / total_w
            g.km += km * weights[o.id] / total_w
            g.revenue += o.price_eur
            g.pallets += o.pallets
            st = stop_by_order.get(o.id)
            if st is not None and st.state == "done":
                g.deliveries += 1
                g.on_time += 1 if st.window_state != "late" else 0
                if st.window_state == "late" and len(late) < 200:
                    late.append(
                        {
                            "order": o.number,
                            "customer": customer.name if customer else o.customer_id,
                            "tour": t.number,
                            "date": t.service_date.isoformat(),
                            "delay_minutes": st.delay_minutes,
                            "city": st.city,
                        }
                    )
    for g in groups["customer"].values():
        g.tours = 0  # Touren sind Kunden nicht eindeutig zuordenbar
    stats = daily_stats(snapshot, span or 1)
    series = [
        {
            "date": s.day.isoformat(),
            "tours": s.tours,
            "deliveries": s.deliveries,
            "otd": round(s.otd, 1) if s.otd is not None else None,
            "cost": round(s.cost, 2),
            "revenue": round(s.revenue, 2),
            "km": round(s.km, 1),
            "cost_per_km": round(s.cost_per_km, 3) if s.cost_per_km else None,
            "utilization": round(s.utilization, 1) if s.utilization is not None else None,
            "saved_km": round(s.saved_km, 1),
            "forecast": s.forecast,
        }
        for d, s in sorted(stats.items())
        if first <= d <= last
    ]
    late.sort(key=lambda r: -float(r["delay_minutes"]))  # type: ignore[arg-type]
    return {
        "from": first.isoformat(),
        "to": last.isoformat(),
        "series": series,
        "by_depot": sorted(
            (g.view() for g in groups["depot"].values()), key=lambda r: str(r["label"])
        ),
        "by_driver": sorted(
            (g.view() for g in groups["driver"].values()), key=lambda r: str(r["label"])
        ),
        "by_vehicle_type": sorted(
            (g.view() for g in groups["vehicle_type"].values()), key=lambda r: str(r["label"])
        ),
        "by_customer": sorted(
            (g.view() for g in groups["customer"].values()),
            key=lambda r: -float(r["revenue"]),  # type: ignore[arg-type]
        ),
        "late_deliveries": late[:50],
        "cost_allocation": "Kundenkosten nach Palettenkilometern geschlüsselt (Näherung)",
    }
