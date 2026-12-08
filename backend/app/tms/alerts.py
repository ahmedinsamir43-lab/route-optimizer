"""Regelbasierte Ereigniserkennung mit Handlungsempfehlungen (Grundlage Control Tower).

Jede Regel prüft den Ist-Zustand einer Tour (``TourLive``) bzw. den Auftragsbestand und
erzeugt ein Ereignis mit Schweregrad (Information, Warnung, Kritisch) und nachvollziehbaren
Empfehlungen. Empfehlungen sind Vorschläge; operative Änderungen bestätigt der Disponent.
"""

from __future__ import annotations

from datetime import datetime

from ..timeplan import LOCAL_TZ
from .config import TmsConfig
from .dataset import Dataset
from .domain import OrderStatus, Priority, Severity
from .live import TourLive

Recommendation = dict[str, str]


def _hhmm(at: datetime) -> str:
    return f"{at.astimezone(LOCAL_TZ):%H:%M}"


def _rec(action: str, label: str, reason: str) -> Recommendation:
    return {"action": action, "label": label, "reason": reason}


def _event(
    kind: str,
    severity: Severity,
    title: str,
    message: str,
    at: datetime,
    live: TourLive | None = None,
    recommendations: list[Recommendation] | None = None,
    order_id: str | None = None,
) -> dict[str, object]:
    tour = live.tour if live else None
    return {
        "id": f"{kind}:{tour.id if tour else order_id}",
        "kind": kind,
        "severity": severity.value,
        "title": title,
        "message": message,
        "at": at.isoformat(),
        "tour_id": tour.id if tour else None,
        "vehicle_id": tour.vehicle_id if tour else None,
        "driver_id": tour.driver_id if tour else None,
        "order_id": order_id,
        "recommendations": recommendations or [],
        "simulated": bool(tour.simulated) if tour else False,
    }


def detect(
    ds: Dataset,
    lives: dict[str, TourLive],
    order_status: dict[str, OrderStatus],
    now: datetime,
    config: TmsConfig,
) -> list[dict[str, object]]:
    events: list[dict[str, object]] = []
    for live in lives.values():
        t = live.tour
        driver = ds.drivers.get(t.driver_id or "")
        vehicle = ds.vehicles.get(t.vehicle_id or "")
        who = f"{t.number} ({vehicle.plate if vehicle else '–'}, {driver.name if driver else '–'})"
        if live.phase == "planned" and "not_started" in live.events:
            late = round((now - t.planned_start).total_seconds() / 60)
            events.append(
                _event(
                    "not_started",
                    Severity.WARNING,
                    "Tour nicht gestartet",
                    f"{who}: geplanter Start vor {late} min, keine Rückmeldung der Fahrer-App.",
                    now,
                    live,
                    [
                        _rec(
                            "contact_driver",
                            "Fahrer kontaktieren",
                            "Start in der Fahrer-App melden",
                        )
                    ],
                )
            )
        if live.phase not in ("in_progress", "aborted"):
            continue
        open_deliveries = [s for s in live.stops if s.kind == "delivery" and s.state != "done"]
        if live.phase == "aborted" and not open_deliveries:
            continue  # Restaufträge bereits übergeben (Ersatztour)

        if "breakdown" in live.events:
            resume = (
                f" Weiterfahrt voraussichtlich gegen {_hhmm(live.resume_at)}."
                if live.resume_at
                else ""
            )
            n_open = len(open_deliveries)
            rest = (
                f"{n_open} Zustellung{'en' if n_open != 1 else ''} offen"
                if n_open
                else "Alle Zustellungen erledigt, Rückfahrt zum Depot offen"
            )
            events.append(
                _event(
                    "breakdown",
                    Severity.CRITICAL,
                    "Fahrzeugpanne",
                    f"{who} steht wegen einer Panne (Pannenhilfe vor Ort).{resume} "
                    f"{rest}; die Tour läuft danach weiter.",
                    now,
                    live,
                    [
                        _rec(
                            "contact_driver",
                            "Fahrer kontaktieren",
                            "Schaden und voraussichtliche Standzeit klären (Nachricht oder Anruf)",
                        ),
                        _rec(
                            "notify_customer", "Kunden informieren", "Betroffene Lieferzeitfenster"
                        ),
                    ],
                )
            )
        violations = [s for s in live.stops if s.window_state == "late" and s.state != "done"]
        if violations and "breakdown" not in live.events:
            names = ", ".join(s.city for s in violations[:3])
            events.append(
                _event(
                    "window_violation",
                    Severity.CRITICAL,
                    "Zeitfensterverletzung droht",
                    f"{who}: voraussichtlich {len(violations)} Lieferzeitfenster verletzt "
                    f"({names}).",
                    now,
                    live,
                    [
                        _rec(
                            "reoptimize",
                            "Reihenfolge prüfen / Tour neu optimieren",
                            "Harte Zeitfenster der offenen Stopps berücksichtigen",
                        ),
                        _rec(
                            "notify_customer",
                            "Kunden über Verspätung informieren",
                            f"Aktuelle Verspätung {round(live.delay_minutes)} min",
                        ),
                    ],
                )
            )
        elif live.delay_minutes >= config.critical_delay_minutes and "breakdown" not in live.events:
            events.append(
                _event(
                    "delay",
                    Severity.CRITICAL,
                    "Kritische Verspätung",
                    f"{who} ist {round(live.delay_minutes)} min hinter Plan.",
                    now,
                    live,
                    [_rec("reoptimize", "Tour neu optimieren", "Verspätung über Schwellenwert")],
                )
            )
        elif live.delay_minutes >= config.risk_delay_minutes and "breakdown" not in live.events:
            events.append(
                _event(
                    "delay",
                    Severity.WARNING,
                    "Verspätungsrisiko",
                    f"{who} ist {round(live.delay_minutes)} min hinter Plan.",
                    now,
                    live,
                    [
                        _rec(
                            "notify_customer",
                            "Kunden vorinformieren",
                            "Puffer im Zeitfenster prüfen",
                        )
                    ],
                )
            )
        if "gps_lost" in live.events and live.last_update:
            minutes = round((now - live.last_update).total_seconds() / 60)
            events.append(
                _event(
                    "gps_lost",
                    Severity.WARNING,
                    "Kein GPS-Signal",
                    f"{who}: letzte Position vor {minutes} min.",
                    live.last_update,
                    live,
                    [
                        _rec(
                            "contact_driver",
                            "Fahrer kontaktieren",
                            "Position und Status telefonisch bestätigen",
                        )
                    ],
                )
            )
        if "route_deviation" in live.events:
            far = "off_route" in live.events
            dist = f" (rund {round(live.off_route_km)} km)" if live.off_route_km else ""
            events.append(
                _event(
                    "route_deviation",
                    Severity.CRITICAL if far else Severity.WARNING,
                    "Fahrzeug weit abseits der geplanten Route"
                    if far
                    else "Abweichung von der geplanten Route",
                    f"{who} weicht{dist} von der geplanten Strecke ab"
                    + (" – Position laut Fahrer-App." if live.position_source == "gps" else "."),
                    now,
                    live,
                    [
                        _rec(
                            "contact_driver",
                            "Fahrer kontaktieren",
                            "Umleitung, Sperrung oder Fehlfahrt klären (Nachricht oder Anruf)",
                        ),
                        *(
                            [
                                _rec(
                                    "reoptimize",
                                    "Reihenfolge ab aktueller Position prüfen",
                                    "ETA der offenen Stopps neu bewerten",
                                )
                            ]
                            if far
                            else []
                        ),
                    ],
                )
            )
        fc = live.forecast
        if fc is not None and fc.state != "ok":
            exceeded = [c for c in fc.checks if c.state != "ok"]
            parts = ", ".join(
                f"{c.label} {c.minutes / 60:.1f} h (Grenze {c.limit / 60:.0f} h)".replace(".", ",")
                for c in exceeded
            )
            over = fc.state == "violation"
            events.append(
                _event(
                    "duty_forecast",
                    Severity.CRITICAL if over else Severity.WARNING,
                    "Voraussichtliche Arbeitszeitüberschreitung"
                    if over
                    else "Arbeitszeit wird knapp",
                    f"{who}: Prognose bis Tourende ({_hhmm(live.eta_end)} Uhr) – {parts}. "
                    "Schätzung ohne Tachographendaten.",
                    now,
                    live,
                    [
                        _rec(
                            "contact_driver",
                            "Fahrer kontaktieren",
                            "Pausen, Restfahrt und Ablösung abstimmen",
                        ),
                        _rec(
                            "reoptimize",
                            "Restplan neu optimieren",
                            "Reihenfolge ab aktueller Position bzw. Stopps an andere Tour abgeben",
                        ),
                        _rec(
                            "notify_customer",
                            "Betroffene Kunden informieren",
                            "Verspätete Zustellungen avisieren",
                        ),
                    ],
                )
            )
        if "unplanned_stop" in live.events:
            events.append(
                _event(
                    "unplanned_stop",
                    Severity.WARNING,
                    "Ungeplanter Halt",
                    f"{who} steht außerhalb eines geplanten Stopps.",
                    now,
                    live,
                    [_rec("contact_driver", "Fahrer kontaktieren", "Ursache des Halts klären")],
                )
            )
        if (
            live.activity == "driving"
            and live.remaining_drive_block_minutes < config.drive_time_warning_minutes
        ):
            events.append(
                _event(
                    "drive_time",
                    Severity.WARNING,
                    "Lenkzeitunterbrechung fällig",
                    f"{who}: noch etwa {round(live.remaining_drive_block_minutes)} min bis zur "
                    "Pflichtpause (45 min nach 4,5 h Lenkzeit, Schätzung).",
                    now,
                    live,
                    [_rec("plan_break", "Pause einplanen", "Art. 7 VO (EG) Nr. 561/2006")],
                )
            )

    urgent = [
        o
        for o in ds.orders.values()
        if order_status[o.id] in (OrderStatus.NEW, OrderStatus.OPEN)
        and o.priority == Priority.URGENT
    ]
    for order in urgent:
        events.append(
            _event(
                "urgent_order",
                Severity.WARNING,
                "Dringender Auftrag ungeplant",
                f"{order.number}: Lieferung bis {order.delivery_window.end:%H:%M} Uhr "
                f"({order.delivery.city}), noch keiner Tour zugeordnet.",
                order.created_at,
                None,
                [_rec("plan_order", "Auftrag einplanen", "Fahrzeug mit freier Kapazität im Depot")],
                order_id=order.id,
            )
        )
    for vehicle in ds.vehicles.values():
        if vehicle.active and vehicle.maintenance_status.startswith(
            ("Wartung fällig", "Wartung überfällig")
        ):
            events.append(
                {
                    **_event(
                        "maintenance",
                        Severity.INFO,
                        "Wartung bald fällig",
                        f"{vehicle.plate}: {vehicle.maintenance_status}.",
                        now,
                    ),
                    "id": f"maintenance:{vehicle.id}",
                    "vehicle_id": vehicle.id,
                }
            )

    order = {Severity.CRITICAL.value: 0, Severity.WARNING.value: 1, Severity.INFO.value: 2}
    events.sort(key=lambda e: (order[str(e["severity"])], str(e["id"])))
    return events
