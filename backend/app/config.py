"""Laufzeitkonfiguration aus Umgebungsvariablen."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _fraction(name: str, default: float) -> float:
    try:
        return min(1.0, max(0.0, float(os.getenv(name, str(default)))))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Kostenmodus und Monatsgrenzen.

    COST_MODE=free (Standard) bleibt in den kostenfreien Kontingenten der Google Maps
    Platform, die je SKU gelten:
      - Live-Verkehr (LIVE_TRAFFIC=true): Matrix und Route mit TRAFFIC_AWARE, abgerechnet
        als „Pro“ (je 5 000 frei). Ist dieses Monatskontingent verbraucht, rechnet die App
        automatisch ohne Verkehrslage weiter.
      - Reserve ohne Verkehr: TRAFFIC_UNAWARE, abgerechnet als „Essentials“ (je 10 000 frei).
      - eine Detailroute mit höchstens 10 Zwischenzielen, ohne Alternativrouten.
    COST_MODE=full aktiviert zusätzlich spritsparende und alternative Routen und die
    Google-Karte (Pro/Enterprise, ohne Grenze; kann Kosten verursachen).

    Die Monatsgrenzen liegen bewusst unter den Freikontingenten (Sicherheitsabstand).
    """

    cost_mode: str
    live_traffic: bool
    max_stops: int
    matrix_elements_per_month: int
    routes_per_month: int
    matrix_traffic_elements_per_month: int
    routes_traffic_per_month: int
    autocomplete_per_month: int
    daily_fraction: float
    usage_store: str

    @property
    def free(self) -> bool:
        return self.cost_mode != "full"


def load_settings() -> Settings:
    cost_mode = os.getenv("COST_MODE", "free").strip().lower()
    free = cost_mode != "full"
    live = os.getenv("LIVE_TRAFFIC", "true").strip().lower() not in ("0", "false", "nein", "no")
    return Settings(
        cost_mode="free" if free else "full",
        live_traffic=live or not free,
        # Essentials erlaubt höchstens 10 Zwischenziele je Detailroute -> 12 Stopps
        max_stops=min(_int("MAX_STOPS", 12 if free else 25), 12 if free else 25),
        matrix_elements_per_month=_int("FREE_MATRIX_ELEMENTS_PER_MONTH", 9000),
        routes_per_month=_int("FREE_ROUTES_PER_MONTH", 9000),
        matrix_traffic_elements_per_month=_int("FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH", 4500),
        routes_traffic_per_month=_int("FREE_ROUTES_TRAFFIC_PER_MONTH", 4500),
        autocomplete_per_month=_int("FREE_AUTOCOMPLETE_PER_MONTH", 9000),
        # Höchstens dieser Anteil des Monatskontingents je Tag (0 = keine Tagesgrenze)
        daily_fraction=_fraction("DAILY_FRACTION", 0.05),
        usage_store=os.getenv("USAGE_STORE", "memory").strip().lower(),
    )
