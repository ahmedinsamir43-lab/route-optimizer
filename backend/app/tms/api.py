"""REST-Schnittstellen des TMS unter /api/tms (lesend; Datenquelle siehe ``runtime``).

Alle Antworten tragen ``meta.source`` und ``meta.simulated``, damit Demo- und
Produktivdaten im Frontend eindeutig unterscheidbar sind. Diese Endpunkte lösen keine
kostenpflichtigen Abfragen bei Karten- oder Routinganbietern aus.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from .alerts import detect
from .analytics import (
    compute_kpis,
    daily_stats,
    effective_order_statuses,
    finance,
    period_range,
    today_lives,
)
from .runtime import Runtime, Snapshot, get_runtime
from .views import driver_rows, order_rows, tour_detail, tour_row, vehicle_rows

router = APIRouter(prefix="/api/tms", tags=["tms"])


def get_snapshot(runtime: Annotated[Runtime, Depends(get_runtime)]) -> Snapshot:
    return runtime.snapshot()


SnapshotDep = Annotated[Snapshot, Depends(get_snapshot)]


def _meta(s: Snapshot) -> dict[str, object]:
    return {
        "source": s.dataset.source,
        "simulated": s.dataset.source == "demo",
        "day": s.dataset.day.isoformat(),
        "now": s.now.isoformat(),
        "clock": {"running": s.clock.running, "speed": s.clock.speed},
        "generated_at": s.dataset.generated_at.isoformat(),
        "routing": "geschätzt (Luftlinie × Umwegfaktor), keine Anbieterabfragen",
    }


@router.get("/overview")
def overview(s: SnapshotDep) -> dict[str, object]:
    ds = s.dataset
    lives = today_lives(s)
    stats = daily_stats(s)
    statuses = effective_order_statuses(ds, lives)
    tours = sorted(lives.values(), key=lambda lv: (lv.tour.planned_start, lv.tour.id))
    return {
        "meta": _meta(s),
        "kpis": compute_kpis(s, lives, stats),
        "tours": [tour_row(lv, ds) for lv in tours],
        "vehicles": vehicle_rows(ds, lives),
        "drivers": driver_rows(ds, lives),
        "notifications": detect(ds, lives, statuses, s.now, s.config),
        "depots": [
            {"id": d.id, "name": d.name, "lat": d.location.lat, "lng": d.location.lng}
            for d in ds.depots.values()
        ],
        "orders_summary": {
            status.value: sum(1 for v in statuses.values() if v == status)
            for status in set(statuses.values())
        },
    }


@router.get("/finance")
def finance_view(
    s: SnapshotDep,
    period: Literal["today", "yesterday", "week", "month", "custom"] = "today",
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
) -> dict[str, object]:
    try:
        first, last = period_range(period, s.dataset.day, start, end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"meta": _meta(s), "period": period, **finance(s, daily_stats(s), first, last)}


@router.get("/tours/{tour_id}")
def tour(tour_id: str, s: SnapshotDep) -> dict[str, object]:
    lives = today_lives(s)
    live = lives.get(tour_id)
    if live is None:
        raise HTTPException(status_code=404, detail="Tour nicht gefunden")
    return {"meta": _meta(s), "tour": tour_detail(live, s.dataset)}


@router.get("/orders")
def orders(s: SnapshotDep) -> dict[str, object]:
    lives = today_lives(s)
    statuses = effective_order_statuses(s.dataset, lives)
    return {"meta": _meta(s), "orders": order_rows(s.dataset, statuses)}


@router.get("/drivers")
def drivers(s: SnapshotDep) -> dict[str, object]:
    return {"meta": _meta(s), "drivers": driver_rows(s.dataset, today_lives(s))}


@router.get("/vehicles")
def vehicles(s: SnapshotDep) -> dict[str, object]:
    return {"meta": _meta(s), "vehicles": vehicle_rows(s.dataset, today_lives(s))}


@router.get("/customers")
def customers(s: SnapshotDep) -> dict[str, object]:
    return {
        "meta": _meta(s),
        "customers": [c.model_dump(mode="json") for c in s.dataset.customers.values()],
    }
