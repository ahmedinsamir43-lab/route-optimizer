"""Monatszähler für kostenpflichtige Google-Anfragen (Schutz des Freikontingents).

Vor jeder Anfrage an Google wird der erwartete Verbrauch reserviert. Würde die
Monatsgrenze überschritten, unterbleibt die Anfrage (HTTP 429). Der Monat folgt der
Abrechnungszeitzone der Google Cloud (America/Los_Angeles).

Speicher:
  USAGE_STORE=firestore  Firestore-Dokument usage/<JJJJ-MM>; übersteht Neustarts und
                         Skalierung auf null (Cloud Run). Liegt im Firestore-Freikontingent.
  USAGE_STORE=memory     Arbeitsspeicher (lokale Entwicklung, Tests).
"""

from __future__ import annotations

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


class UsageStore(Protocol):
    def reserve(self, month: str, kind: str, amount: int, limit: int) -> bool: ...

    def snapshot(self, month: str) -> dict[str, int]: ...


class MemoryUsageStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, int]] = {}
        self._lock = threading.Lock()

    def reserve(self, month: str, kind: str, amount: int, limit: int) -> bool:
        with self._lock:
            counters = self._data.setdefault(month, {})
            used = counters.get(kind, 0)
            if used + amount > limit:
                return False
            counters[kind] = used + amount
            return True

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

    def reserve(self, month: str, kind: str, amount: int, limit: int) -> bool:
        ref = self._ref(month)
        firestore = self._firestore

        @firestore.transactional
        def run(transaction) -> bool:
            snapshot = ref.get(transaction=transaction)
            used = int((snapshot.to_dict() or {}).get(kind, 0)) if snapshot.exists else 0
            if used + amount > limit:
                return False
            transaction.set(ref, {kind: used + amount}, merge=True)
            return True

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

    def _effective_limit(self, kind: str) -> int:
        # Erweiterter Modus: nur zählen, nicht begrenzen (Kosten bewusst in Kauf genommen)
        return self.limit(kind) if self.settings.free else 2**62

    def try_reserve(self, kind: str, amount: int = 1) -> bool:
        """Reserviert, falls die Monatsgrenze es zulässt; sonst False (ohne Ausnahme)."""
        return self.store.reserve(current_month(), kind, amount, self._effective_limit(kind))

    def reserve(self, kind: str, amount: int = 1) -> None:
        if not self.try_reserve(kind, amount):
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Monatliches Freikontingent für {LABELS[kind]} ist ausgeschöpft. "
                    "Neue Anfragen sind ab dem nächsten Monat wieder möglich."
                ),
            )

    def overview(self) -> dict[str, dict[str, int]]:
        used = self.store.snapshot(current_month())
        return {kind: {"used": int(used.get(kind, 0)), "limit": self.limit(kind)} for kind in KINDS}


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
