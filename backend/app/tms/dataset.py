"""Datenbestand eines Arbeitsbereichs (Demo-Sandbox oder Betrieb).

Ein ``Dataset`` enthält alle Stamm- und Bewegungsdaten eines Arbeitsbereichs. Demo- und
Betriebsdaten liegen in getrennten Objekten (``source``) und werden nie vermischt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time

from .domain import (
    AuditEntry,
    Customer,
    Depot,
    Driver,
    Incident,
    Message,
    Order,
    Proposal,
    Tour,
    TourStatus,
    User,
    Vehicle,
)


@dataclass
class Dataset:
    day: date
    source: str  # "demo" | "live"
    generated_at: datetime
    depots: dict[str, Depot]
    customers: dict[str, Customer]
    vehicles: dict[str, Vehicle]
    drivers: dict[str, Driver]
    orders: dict[str, Order]
    tours: dict[str, Tour]
    archive_orders: dict[str, Order] = field(default_factory=dict)
    history_tours: list[Tour] = field(default_factory=list)  # unveränderlich (Demo)
    incidents: dict[str, Incident] = field(default_factory=dict)
    proposals: dict[str, Proposal] = field(default_factory=dict)
    audit: list[AuditEntry] = field(default_factory=list)
    users: dict[str, User] = field(default_factory=dict)
    messages: dict[str, Message] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)
    # Zwischenspeicher für Auswertungen vergangener Touren (Schlüssel: ID, Revision, Tag)
    eval_cache: dict = field(default_factory=dict, repr=False)  # type: ignore[type-arg]

    def all_tours(self) -> list[Tour]:
        return [*self.history_tours, *self.tours.values()]

    def tours_on(self, day: date) -> list[Tour]:
        return [t for t in self.tours.values() if t.service_date == day]

    def tours_active_on(self, day: date) -> list[Tour]:
        """Touren des Tages und frühere, die in den Tag hineinreichen (Übernacht-Touren im
        Schichtbetrieb) oder laut Fahrer-App noch laufen."""
        from ..timeplan import LOCAL_TZ

        midnight = datetime.combine(day, time(0), tzinfo=LOCAL_TZ)
        return [
            t
            for t in self.tours.values()
            if t.service_date == day
            or (
                t.service_date < day
                and (t.planned_end > midnight or t.status == TourStatus.IN_PROGRESS)
            )
        ]

    def tours_between(self, first: date, last: date) -> list[Tour]:
        return [t for t in self.all_tours() if first <= t.service_date <= last]

    def order(self, order_id: str) -> Order:
        return self.orders.get(order_id) or self.archive_orders[order_id]

    def find_order(self, order_id: str) -> Order | None:
        return self.orders.get(order_id) or self.archive_orders.get(order_id)

    def next_number(self, key: str) -> int:
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    @property
    def simulated(self) -> bool:
        return self.source == "demo"
