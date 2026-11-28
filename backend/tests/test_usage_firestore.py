"""FirestoreUsageStore gegen eine nachgebildete Firestore-Schnittstelle."""

from __future__ import annotations

import sys
import types

import pytest


class _Snapshot:
    def __init__(self, data: dict | None) -> None:
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return dict(self._data) if self._data is not None else None


class _Doc:
    def __init__(self, db: dict, key: str) -> None:
        self._db, self._key = db, key

    def get(self, transaction=None) -> _Snapshot:
        return _Snapshot(self._db.get(self._key))


class _Transaction:
    def __init__(self, db: dict) -> None:
        self._db = db

    def set(self, ref: _Doc, data: dict, merge: bool = False) -> None:
        current = dict(self._db.get(ref._key, {})) if merge else {}
        current.update(data)
        self._db[ref._key] = current


class _Client:
    db: dict = {}

    def collection(self, name: str):
        client = self

        class _Col:
            def document(self, key: str) -> _Doc:
                return _Doc(client.db, f"{name}/{key}")

        return _Col()

    def transaction(self) -> _Transaction:
        return _Transaction(self.db)


@pytest.fixture
def fake_firestore(monkeypatch):
    module = types.ModuleType("google.cloud.firestore")
    module.Client = _Client
    module.transactional = lambda fn: fn
    _Client.db = {}
    monkeypatch.setitem(sys.modules, "google.cloud.firestore", module)
    import google.cloud

    monkeypatch.setattr(google.cloud, "firestore", module, raising=False)
    return _Client.db


def test_firestore_store_reserves_and_reports(fake_firestore) -> None:
    from app.usage import FirestoreUsageStore

    store = FirestoreUsageStore()
    month, day = "2026-11", "d-2026-11-28"
    periods = [(month, 100), (day, 80)]
    assert store.snapshot(month) == {}
    assert store.reserve(periods, "matrix_elements", 36) is None
    assert store.reserve(periods, "matrix_elements", 36) is None
    # 108 > 100 (Monat) und 108 > 80 (Tag): gemeldet wird der erste verletzte Zeitraum
    assert store.reserve(periods, "matrix_elements", 36) == month
    assert store.reserve([(month, 200), (day, 80)], "matrix_elements", 36) == day
    assert store.reserve(periods, "routes", 1) is None
    assert store.snapshot(month) == {"matrix_elements": 72, "routes": 1}
    assert fake_firestore[f"usage/{day}"] == {"matrix_elements": 72, "routes": 1}
