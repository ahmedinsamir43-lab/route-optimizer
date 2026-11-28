"""Laufzeitkonfiguration aus Umgebungsvariablen."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Kostenmodus und Monatsgrenzen.

    COST_MODE=free (Standard) nutzt ausschließlich SKUs der Stufe „Essentials“ der
    Google Maps Platform (je 10 000 kostenfreie Ereignisse pro Monat und SKU):
      - Matrix ohne Verkehrslage (TRAFFIC_UNAWARE)
      - eine Detailroute mit höchstens 10 Zwischenzielen, ohne Alternativrouten
    COST_MODE=full aktiviert Live-Verkehr sowie spritsparende und alternative Routen
    (Stufen Pro/Enterprise mit kleineren Freikontingenten, danach kostenpflichtig).

    Die Monatsgrenzen liegen bewusst unter den Freikontingenten (Sicherheitsabstand).
    """

    cost_mode: str
    max_stops: int
    matrix_elements_per_month: int
    routes_per_month: int
    autocomplete_per_month: int
    usage_store: str

    @property
    def free(self) -> bool:
        return self.cost_mode != "full"


def load_settings() -> Settings:
    cost_mode = os.getenv("COST_MODE", "free").strip().lower()
    free = cost_mode != "full"
    return Settings(
        cost_mode="free" if free else "full",
        # Essentials erlaubt höchstens 10 Zwischenziele je Detailroute -> 12 Stopps
        max_stops=min(_int("MAX_STOPS", 12 if free else 25), 12 if free else 25),
        matrix_elements_per_month=_int("FREE_MATRIX_ELEMENTS_PER_MONTH", 9000),
        routes_per_month=_int("FREE_ROUTES_PER_MONTH", 9000),
        autocomplete_per_month=_int("FREE_AUTOCOMPLETE_PER_MONTH", 9000),
        usage_store=os.getenv("USAGE_STORE", "memory").strip().lower(),
    )
