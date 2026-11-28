"""Monats- und Tageszähler für kostenpflichtige Google-Anfragen (Schutz des Freikontingents).

Vor jeder Anfrage an Google wird der erwartete Verbrauch reserviert, und zwar atomar
gegen die Monatsgrenze und gegen die Tagesgrenze (Anteil DAILY_FRACTION des
Monatskontingents). Die Tagesgrenze verhindert, dass ein einzelner Tag, etwa durch
automatisierte Zugriffe auf die öffentliche Seite, das ganze Monatskontingent verbraucht.
Würde eine Grenze überschritten, unterbleibt die Anfrage (HTTP 429). Monat und Tag folgen
der Abrechnungszeitzone der Google Cloud (America/Los_Angeles).

Speicher:
  USAGE_STORE=firestore  Firestore-Dokumente usage/<JJJJ-MM> und usage/d-<JJJJ-MM-TT>;
                         überstehen Neustarts und Skalierung auf null (Cloud Run).
  USAGE_STORE=memory     Arbeitsspeicher (lokale Entwicklung, Tests).
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .config import Settings

BILLING_TZ = ZoneInfo("America/Los_Angeles")

MATRIX_TRAFFIC = "matrix_traffic_elements"  # SKU Compute Route Matrix Pro
ROUTES_TRAFFIC = "routes_traffic"  # SKU Compute Routes Pro
MATRIX = "matrix_elements"  # SKU Compute Route Matrix Essentials
ROUTES = "routes"  # SKU Compute Routes Essentials
AUTOCOMPLETE = "autocomplete"

KINDS = (MATRIX_TRAFFIC, ROUTES_TRAFFIC, MATRIX, ROUTES, AUTOCOMPLETE)

LABELS = {
    MATRIX_TRAFFIC: "Distanzmatrix mit Live-Verkehr",
    ROUTES_TRAFFIC: "Detailrouten mit Live-Verkehr",
    MATRIX: "Distanzmatrix",
    ROUTES: "Detailrouten",
    AUTOCOMPLETE: "Adressvorschläge",
}


def current_month() -> str:
    return datetime.now(BILLING_TZ).strftime("%Y-%m")


def current_day() -> str:
    return "d-" + datetime.now(BILLING_TZ).strftime("%Y-%m-%d")


# Zeitraum (Dokumentschlüssel) und Grenze; alle Zeiträume werden gemeinsam geprüft
Periods = list[tuple[str, int]]


class UsageStore(Protocol):
    def reserve(self, periods: Periods, kind: str, amount: int) -> str | None:
        """Bucht in allen Zeiträumen oder in keinem. Rückgabe: None bei Erfolg,
        sonst der Schlüssel des Zeitraums, dessen Grenze überschritten würde."""
        ...

    def snapshot(self, period: str) -> dict[str, int]: ...


class MemoryUsageStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, int]] = {}
        self._lock = threading.Lock()

    def reserve(self, periods: Periods, kind: str, amount: int) -> str | None:
        with self._lock:
            for key, limit in periods:
                if self._data.get(key, {}).get(kind, 0) + amount > limit:
                    return key
            for key, _ in periods:
                counters = self._data.setdefault(key, {})
                counters[kind] = counters.get(kind, 0) + amount
            return None

    def snapshot(self, month: str) -> dict[str, int]:
        with self._lock:
            return dict(self._data.get(month, {}))

    def reset(self) -> None:
        with self._lock:
            self._data.clear()


class FirestoreUsageStore:
    """Atomare Zähler in Firestore (Transaktion: lesen, prüfen, schreiben)."""

    def __init__(self, collection: str = "usage") -> None:
        from google.cloud import firestore  # erst bei Bedarf laden

        self._firestore = firestore
        self._client = firestore.Client()
        self._collection = collection

    def _ref(self, month: str):
        return self._client.collection(self._collection).document(month)

    def reserve(self, periods: Periods, kind: str, amount: int) -> str | None:
        refs = [(key, self._ref(key), limit) for key, limit in periods]
        firestore = self._firestore

        @firestore.transactional
        def run(transaction) -> str | None:
            # In Firestore-Transaktionen müssen alle Lesezugriffe vor den Schreibzugriffen liegen
            used: list[int] = []
            for _, ref, _ in refs:
                snapshot = ref.get(transaction=transaction)
                data = (snapshot.to_dict() or {}) if snapshot.exists else {}
                used.append(int(data.get(kind, 0)))
            for (key, _, limit), current in zip(refs, used, strict=True):
                if current + amount > limit:
                    return key
            for (_, ref, _), current in zip(refs, used, strict=True):
                transaction.set(ref, {kind: current + amount}, merge=True)
            return None

        return run(self._client.transaction())

    def snapshot(self, month: str) -> dict[str, int]:
        snapshot = self._ref(month).get()
        data = (snapshot.to_dict() or {}) if snapshot.exists else {}
        return {k: int(v) for k, v in data.items() if isinstance(v, int | float)}


@dataclass
class UsageGuard:
    settings: Settings
    store: UsageStore

    def limit(self, kind: str) -> int:
        return {
            MATRIX_TRAFFIC: self.settings.matrix_traffic_elements_per_month,
            ROUTES_TRAFFIC: self.settings.routes_traffic_per_month,
            MATRIX: self.settings.matrix_elements_per_month,
            ROUTES: self.settings.routes_per_month,
            AUTOCOMPLETE: self.settings.autocomplete_per_month,
        }[kind]

    def daily_limit(self, kind: str) -> int | None:
        fraction = self.settings.daily_fraction
        if fraction <= 0:
            return None
        return max(1, math.ceil(self.limit(kind) * fraction))

    def _periods(self, kind: str) -> Periods:
        if not self.settings.free:
            # Erweiterter Modus: nur zählen, nicht begrenzen (Kosten bewusst in Kauf genommen)
            return [(current_month(), 2**62)]
        periods: Periods = [(current_month(), self.limit(kind))]
        daily = self.daily_limit(kind)
        if daily is not None:
            periods.append((current_day(), daily))
        return periods

    def _try(self, kind: str, amount: int) -> str | None:
        return self.store.reserve(self._periods(kind), kind, amount)

    def try_reserve(self, kind: str, amount: int = 1) -> bool:
        """Reserviert, falls Monats- und Tagesgrenze es zulassen; sonst False."""
        return self._try(kind, amount) is None

    def reserve(self, kind: str, amount: int = 1) -> None:
        blocked = self._try(kind, amount)
        if blocked is None:
            return
        if blocked.startswith("d-"):
            detail = (
                f"Das heutige Kontingent für {LABELS[kind]} ist ausgeschöpft. "
                "Neue Anfragen sind ab morgen wieder möglich."
            )
        else:
            detail = (
                f"Monatliches Freikontingent für {LABELS[kind]} ist ausgeschöpft. "
                "Neue Anfragen sind ab dem nächsten Monat wieder möglich."
            )
        raise HTTPException(status_code=429, detail=detail)

    def overview(self) -> dict[str, dict[str, int]]:
        month = self.store.snapshot(current_month())
        day = self.store.snapshot(current_day())
        result: dict[str, dict[str, int]] = {}
        for kind in KINDS:
            entry = {"used": int(month.get(kind, 0)), "limit": self.limit(kind)}
            daily = self.daily_limit(kind)
            if daily is not None:
                entry["today"] = int(day.get(kind, 0))
                entry["today_limit"] = daily
            result[kind] = entry
        return result


_memory_store = MemoryUsageStore()
_firestore_store: FirestoreUsageStore | None = None


def get_store(settings: Settings) -> UsageStore:
    global _firestore_store
    if settings.usage_store == "firestore":
        if _firestore_store is None:
            _firestore_store = FirestoreUsageStore()
        return _firestore_store
    return _memory_store


def reset_memory_store() -> None:
    _memory_store.reset()
