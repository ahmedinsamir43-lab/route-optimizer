"""Kennzahlen (KPIs) und Finanzauswertung – ausschließlich aus den Datensätzen berechnet.

Definitionen (Formeln auch in docs/ARCHITECTURE.md, Abschnitt „Kennzahlen“):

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

from .demo import Dataset
from .domain import CostBreakdown, LiveState, OrderStatus, Tour
from .live import TourLive, effective_order_status, evaluate
from .runtime import Snapshot

_history_cache: dict[int, dict[str, TourLive]] = {}


def history_lives(snapshot: Snapshot) -> dict[str, TourLive]:
    """Historische Touren nach Abschluss (unveränderlich, daher zwischengespeichert)."""
    key = id(snapshot.dataset)
    cached = _history_cache.get(key)
    if cached is None:
        _history_cache.clear()
        cached = {
            t.id: evaluate(t, t.planned_end + timedelta(hours=12), snapshot.config)
            for t in snapshot.dataset.history_tours
        }
        _history_cache[key] = cached
    return cached


def today_lives(snapshot: Snapshot) -> dict[str, TourLive]:
    return {
        t.id: evaluate(t, snapshot.now, snapshot.config) for t in snapshot.dataset.tours.values()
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


def daily_stats(snapshot: Snapshot) -> dict[date, DayStats]:
    ds = snapshot.dataset
    out: dict[date, DayStats] = {}
    for d in range(snapshot.config.history_days, -1, -1):
        day = ds.day - timedelta(days=d)
        out[day] = DayStats(day)
    for live in history_lives(snapshot).values():
        day = live.tour.planned_start.date()
        if day in out:
            cost, km = _tour_cost(live)
            out[day].add(live, ds, cost, km)
    today = out[ds.day]
    today.forecast = True
    for live in today_lives(snapshot).values():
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
    planned = [lv for lv in lives.values() if lv.phase == "planned"]
    completed = [lv for lv in lives.values() if lv.phase == "completed"]
    busy_drivers = {lv.tour.driver_id for lv in lives.values() if lv.phase != "completed"}
    available_drivers = [
        d for d in ds.drivers.values() if d.id not in busy_drivers and d.status.value == "available"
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
        if o.delivery_window.end.date() == ds.day and order_status[o.id] not in finished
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
                "fleet": len(ds.vehicles),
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
                "total": len(ds.drivers),
                "absent": sum(1 for d in ds.drivers.values() if d.status.value != "available"),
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
