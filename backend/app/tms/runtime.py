"""Arbeitsbereiche, Uhren und Datenhaltung des TMS.

**Demo** (``source="demo"``): Jede Browsersitzung erhält eine eigene Sandbox mit einer
Kopie des deterministischen Demodatensatzes und einer eigenen Simulationsuhr (Start
10:30 Uhr, Pause/Tempo/Zeitsprung steuerbar). Änderungen wirken nur in dieser Sandbox
und werden nie persistiert; die unveränderliche Historie wird zwischen Sandboxen geteilt.

**Betrieb** (``source="live"``): Ein gemeinsamer Arbeitsbereich mit Echtzeituhr. Jede
Änderung wird sofort geschrieben (``TMS_LIVE_STORE``: ``file`` = JSON-Datei, Standard
lokal; ``firestore`` = Cloud Firestore; ``memory`` = flüchtig, für Tests).

Demo- und Betriebsdaten liegen in getrennten Objekten und Speichern.
"""

from __future__ import annotations

import copy
import json
import os
import secrets
import threading
import time as _time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from ..timeplan import LOCAL_TZ
from .config import TmsConfig, apply_settings, config_to_dict, load_config
from .dataset import Dataset
from .demo import (
    REST_DAY_REASON,
    SIM_DAY_START,
    build_demo_dataset,
    local_dt,
    retime_open_orders,
)
from .devices import DeviceRegistry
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
    User,
    Vehicle,
)

SIM_DAY_END = time(23, 0)
MAX_SANDBOXES = int(os.getenv("TMS_DEMO_MAX_SANDBOXES", "40"))
SANDBOX_IDLE_S = 4 * 3600
MAX_AUDIT = 2000


# --------------------------------------------------------------------------- Uhren


class SimClock:
    """Simulationsuhr: läuft mit wählbarem Tempo ab 10:30 Uhr des Demotags."""

    controllable = True
    # True: Zeit ist simuliert (Gerätezeitstempel werden ignoriert)
    simulated_time = True

    def __init__(self, day: date, speed: float = 1.0) -> None:
        self.day = day
        self.speed = speed
        self.running = True
        self._anchor_real = datetime.now(LOCAL_TZ)
        self._anchor_sim = local_dt(day, SIM_DAY_START)
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            if not self.running:
                return self._anchor_sim
            elapsed = datetime.now(LOCAL_TZ) - self._anchor_real
            sim = self._anchor_sim + elapsed * self.speed
            limit = local_dt(self.day, SIM_DAY_END)
            if sim > limit:
                # Tagesende erreicht: Uhr bleibt stehen (Zurücksetzen über die Steuerung)
                self._anchor_sim, self._anchor_real, self.running = (
                    limit,
                    datetime.now(LOCAL_TZ),
                    False,
                )
                return limit
            return sim

    def _rebase(self) -> None:
        current = self.now()
        with self._lock:
            self._anchor_real = datetime.now(LOCAL_TZ)
            self._anchor_sim = current

    def pause(self) -> None:
        self._rebase()
        self.running = False

    def start(self) -> None:
        self._anchor_real = datetime.now(LOCAL_TZ)
        self.running = True

    def set_speed(self, speed: float) -> None:
        self._rebase()
        self.speed = max(0.0, min(120.0, speed))

    def reset(self) -> None:
        self._anchor_real = datetime.now(LOCAL_TZ)
        self._anchor_sim = local_dt(self.day, SIM_DAY_START)
        self.running = True

    def set_time(self, moment: datetime) -> None:
        self._anchor_real = datetime.now(LOCAL_TZ)
        self._anchor_sim = moment


class RealtimeDemoClock(SimClock):
    """Demo in Echtzeit: reale Ortszeit, nicht steuerbar. Die Daten bleiben simuliert
    (Touren ohne Fahrergerät bewegen sich nach Plan und Szenario)."""

    controllable = False
    simulated_time = False

    def now(self) -> datetime:
        return datetime.now(LOCAL_TZ)

    def pause(self) -> None:  # Echtzeit: keine Steuerung
        return None

    def start(self) -> None:
        return None

    def set_speed(self, speed: float) -> None:
        return None

    def reset(self) -> None:
        return None

    def set_time(self, moment: datetime) -> None:
        return None


class RealClock:
    controllable = False
    running = True
    speed = 1.0

    def now(self) -> datetime:
        return datetime.now(LOCAL_TZ)


Clock = SimClock | RealClock


# --------------------------------------------------------------------------- Persistenz

COLLECTIONS: dict[str, type[BaseModel]] = {
    "depots": Depot,
    "customers": Customer,
    "vehicles": Vehicle,
    "drivers": Driver,
    "orders": Order,
    "tours": Tour,
    "incidents": Incident,
    "proposals": Proposal,
    "users": User,
    "audit": AuditEntry,
    "messages": Message,
}
Change = tuple[str, str, dict[str, Any] | None]  # (Sammlung, ID, Dokument oder None = löschen)


class Persistence(Protocol):
    name: str

    def load(self) -> dict[str, dict[str, dict[str, Any]]]: ...

    def save(self, changes: list[Change]) -> None: ...


class MemoryPersistence:
    name = "memory"

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, dict[str, Any]]] = {}

    def load(self) -> dict[str, dict[str, dict[str, Any]]]:
        return copy.deepcopy(self.docs)

    def save(self, changes: list[Change]) -> None:
        for coll, doc_id, doc in changes:
            bucket = self.docs.setdefault(coll, {})
            if doc is None:
                bucket.pop(doc_id, None)
            else:
                bucket[doc_id] = doc


class FilePersistence(MemoryPersistence):
    """JSON-Datei (lokaler Betrieb, eine Instanz). Schreiben atomar per Umbenennen."""

    name = "file"

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        if path.exists():
            self.docs = json.loads(path.read_text(encoding="utf-8"))

    def save(self, changes: list[Change]) -> None:
        super().save(changes)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.docs, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)


class FirestorePersistence:
    """Cloud Firestore (Cloud Run). Sammlungen mit Präfix ``tms_live_``."""

    name = "firestore"

    def __init__(self, prefix: str = "tms_live_") -> None:
        from google.cloud import firestore  # erst bei Bedarf laden

        self._client = firestore.Client()
        self._prefix = prefix

    def load(self) -> dict[str, dict[str, dict[str, Any]]]:
        out: dict[str, dict[str, dict[str, Any]]] = {}
        for coll in [*COLLECTIONS, "meta"]:
            out[coll] = {
                doc.id: doc.to_dict() or {}
                for doc in self._client.collection(self._prefix + coll).stream()
            }
        return out

    def save(self, changes: list[Change]) -> None:
        for start in range(0, len(changes), 400):
            batch = self._client.batch()
            for coll, doc_id, doc in changes[start : start + 400]:
                ref = self._client.collection(self._prefix + coll).document(doc_id)
                if doc is None:
                    batch.delete(ref)
                else:
                    batch.set(ref, doc)
            batch.commit()


def make_persistence() -> Persistence:
    kind = os.getenv("TMS_LIVE_STORE", "file").strip().lower()
    if kind == "firestore":
        return FirestorePersistence()
    if kind == "memory":
        return MemoryPersistence()
    default = Path(__file__).resolve().parents[2] / "data" / "tms-live.json"
    return FilePersistence(Path(os.getenv("TMS_LIVE_FILE", str(default))))


def _dump(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


# --------------------------------------------------------------------------- Arbeitsbereich


@dataclass
class Actor:
    user: str
    role: str


@dataclass
class Snapshot:
    dataset: Dataset
    now: datetime
    clock: Clock
    config: TmsConfig
    workspace: Workspace | None = None
    # vom Befehl gesetzte Protokollangaben (z. B. ID eines neu angelegten Objekts)
    audit: dict[str, str] = field(default_factory=dict)

    def mark(self, collection: str, obj: BaseModel | None, obj_id: str | None = None) -> None:
        if self.workspace is not None:
            self.workspace.mark(collection, obj, obj_id)


@dataclass
class Workspace:
    key: str
    dataset: Dataset
    config: TmsConfig
    clock: Clock
    persistence: Persistence | None = None
    lock: threading.RLock = field(default_factory=threading.RLock)
    last_access: float = field(default_factory=_time.monotonic)
    created_at: datetime = field(default_factory=lambda: datetime.now(LOCAL_TZ))
    # Verbindungsstatus der Fahrergeräte (nur Arbeitsspeicher)
    devices: DeviceRegistry = field(default_factory=DeviceRegistry)
    _changes: list[Change] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return self.dataset.source

    def snapshot(self) -> Snapshot:
        self.last_access = _time.monotonic()
        if isinstance(self.clock, RealClock):
            self.dataset.day = datetime.now(LOCAL_TZ).date()
        return Snapshot(self.dataset, self.clock.now(), self.clock, self.config, self)

    # -- Änderungen ----------------------------------------------------------------------
    def mark(self, collection: str, obj: BaseModel | None, obj_id: str | None = None) -> None:
        """Geändertes Objekt zum Schreiben vormerken (``None`` = löschen)."""
        doc_id = obj_id or getattr(obj, "id", None)
        assert doc_id is not None
        self._changes.append((collection, doc_id, None if obj is None else _dump(obj)))

    @contextmanager
    def change(
        self,
        actor: Actor,
        action: str,
        entity: str,
        entity_id: str | None = None,
        detail: str | None = None,
        audit: bool = True,
    ) -> Iterator[Snapshot]:
        """Änderung unter Sperre; danach Protokoll und Schreiben aller vorgemerkten Objekte."""
        with self.lock:
            self._changes = []
            counters = dict(self.dataset.counters)
            snap = self.snapshot()
            try:
                yield snap
            except BaseException:
                # Fehlgeschlagene Änderung: nichts schreiben (Prüfungen erfolgen vor Mutation)
                self._changes = []
                raise
            if self.dataset.counters != counters:
                self.save_meta()
            if audit:
                entry = AuditEntry(
                    id=f"A-{_time.time_ns()}-{secrets.token_hex(2)}",
                    at=snap.now,
                    user=actor.user,
                    role=actor.role,
                    action=action,
                    entity=entity,
                    entity_id=snap.audit.get("entity_id", entity_id),
                    detail=snap.audit.get("detail", detail),
                )
                self.dataset.audit.append(entry)
                if len(self.dataset.audit) > MAX_AUDIT:
                    del self.dataset.audit[: len(self.dataset.audit) - MAX_AUDIT]
                self.mark("audit", entry)
            self.flush()

    def flush(self) -> None:
        changes, self._changes = self._changes, []
        if self.persistence is not None and changes:
            # letzte Fassung je Dokument genügt
            latest: dict[tuple[str, str], Change] = {}
            for c in changes:
                latest[(c[0], c[1])] = c
            self.persistence.save(list(latest.values()))

    def save_meta(self) -> None:
        self._changes.append(
            (
                "meta",
                "state",
                {"counters": self.dataset.counters, "settings": config_to_dict(self.config)},
            )
        )

    def update_config(self, values: dict[str, object]) -> None:
        self.config = apply_settings(self.config, values)
        self.save_meta()


# --------------------------------------------------------------------------- Demo


class DemoManager:
    """Demodaten je Tag (geteilt) und Sandboxen je Sitzung (Kopie, eigene Uhr)."""

    def __init__(self, config: TmsConfig, day: date | None = None) -> None:
        self.config = config
        self._fixed_day = day
        self._base: Dataset | None = None
        self._cache: dict[Any, Any] = {}
        self._sandboxes: dict[str, Workspace] = {}
        self._lock = threading.Lock()

    def today(self) -> date:
        return self._fixed_day or datetime.now(LOCAL_TZ).date()

    def base(self) -> Dataset:
        with self._lock:
            day = self.today()
            if self._base is None or self._base.day != day:
                # Tageswechsel: Sandboxen bleiben bestehen und übernehmen beim nächsten Zugriff
                # die Touren des neuen Tages (Kopplungen, Nachrichten, Änderungen bleiben)
                self._base = build_demo_dataset(day, self.config)
                self._cache = {}
            return self._base

    def _copy(self, base: Dataset) -> Dataset:
        return Dataset(
            day=base.day,
            source="demo",
            generated_at=base.generated_at,
            depots=copy.deepcopy(base.depots),
            customers=copy.deepcopy(base.customers),
            vehicles=copy.deepcopy(base.vehicles),
            drivers=copy.deepcopy(base.drivers),
            orders=copy.deepcopy(base.orders),
            tours=copy.deepcopy(base.tours),
            archive_orders=base.archive_orders,  # unverändert, geteilt
            history_tours=base.history_tours,  # unverändert, geteilt
            counters=dict(base.counters),
            eval_cache=self._cache,
        )

    def _roll_over(self, ws: Workspace, base: Dataset) -> None:
        """Sandbox auf den neuen Tag fortschreiben: neue Touren und Aufträge aus dem
        Tagesdatensatz, Dienstplan (Ruhetage) der Fahrer; Bestehendes bleibt unverändert."""
        ds = ws.dataset
        for tour_id, tour in base.tours.items():
            if tour_id not in ds.tours:  # Übernacht-Touren hat die Sandbox bereits
                ds.tours[tour_id] = copy.deepcopy(tour)
        for order_id, order in base.orders.items():
            if order_id not in ds.orders:
                ds.orders[order_id] = copy.deepcopy(order)
        for driver_id, planned in base.drivers.items():
            driver = ds.drivers.get(driver_id)
            if driver is None:
                continue
            own = [a for a in driver.absences if a.reason != REST_DAY_REASON]
            rest = [a for a in planned.absences if a.reason == REST_DAY_REASON]
            driver.absences = sorted([*own, *copy.deepcopy(rest)], key=lambda a: a.start)
            driver.shift_start, driver.shift_end = planned.shift_start, planned.shift_end
        for key, value in base.counters.items():
            ds.counters[key] = max(ds.counters.get(key, 0), value)
        ds.day = base.day
        ds.eval_cache = self._cache
        if isinstance(ws.clock, SimClock):
            ws.clock.day = base.day
            ws.clock.reset()  # steuerbare Uhr: Beginn des neuen Tages; Echtzeit: ohne Wirkung

    def sandbox(self, sid: str | None) -> tuple[str, Workspace, bool]:
        """Sandbox zur Sitzungskennung; neu angelegt, wenn unbekannt oder abgelaufen."""
        base = self.base()
        with self._lock:
            self._evict()
            if sid and sid in self._sandboxes:
                ws = self._sandboxes[sid]
                if ws.dataset.day != base.day:
                    self._roll_over(ws, base)
                return sid, ws, False
            new_sid = sid if sid and len(sid) >= 16 else secrets.token_urlsafe(18)
            dataset = self._copy(base)
            clock: SimClock
            if self._fixed_day is not None:
                clock = SimClock(base.day)  # fester Tag (Tests): steuerbare Simulationsuhr
            else:
                clock = RealtimeDemoClock(base.day)
                retime_open_orders(dataset, clock.now())
            ws = Workspace(key=f"demo:{new_sid}", dataset=dataset, config=self.config, clock=clock)
            self._sandboxes[new_sid] = ws
            return new_sid, ws, True

    def reset(self, sid: str) -> Workspace:
        with self._lock:
            self._sandboxes.pop(sid, None)
        return self.sandbox(sid)[1]

    def _evict(self) -> None:
        now = _time.monotonic()
        for key, ws in list(self._sandboxes.items()):
            if now - ws.last_access > SANDBOX_IDLE_S:
                del self._sandboxes[key]
        while len(self._sandboxes) >= MAX_SANDBOXES:
            oldest = min(self._sandboxes, key=lambda k: self._sandboxes[k].last_access)
            del self._sandboxes[oldest]

    @property
    def sandbox_count(self) -> int:
        return len(self._sandboxes)


# --------------------------------------------------------------------------- Betrieb


class LiveManager:
    """Gemeinsamer Produktivbereich mit persistenter Datenhaltung."""

    def __init__(self, config: TmsConfig, persistence: Persistence | None = None) -> None:
        self.config = config
        self._persistence = persistence
        self._workspace: Workspace | None = None
        self._lock = threading.Lock()

    def workspace(self) -> Workspace:
        with self._lock:
            if self._workspace is None:
                self._workspace = self._load()
            return self._workspace

    def _load(self) -> Workspace:
        persistence = self._persistence or make_persistence()
        docs = persistence.load()

        def items(coll: str) -> dict[str, Any]:
            model = COLLECTIONS[coll]
            return {k: model.model_validate(v) for k, v in docs.get(coll, {}).items()}

        meta = docs.get("meta", {}).get("state", {})
        config = self.config
        if meta.get("settings"):
            try:
                config = apply_settings(config, meta["settings"])
            except (ValueError, TypeError):
                config = self.config
        audit = sorted(items("audit").values(), key=lambda a: a.at)[-MAX_AUDIT:]
        dataset = Dataset(
            day=datetime.now(LOCAL_TZ).date(),
            source="live",
            generated_at=datetime.now(LOCAL_TZ),
            depots=items("depots"),
            customers=items("customers"),
            vehicles=items("vehicles"),
            drivers=items("drivers"),
            orders=items("orders"),
            tours=items("tours"),
            incidents=items("incidents"),
            proposals=items("proposals"),
            audit=audit,
            users=items("users"),
            messages=items("messages"),
            counters=dict(meta.get("counters", {})),
        )
        ws = Workspace(
            key="live", dataset=dataset, config=config, clock=RealClock(), persistence=persistence
        )
        from .auth import bootstrap_admin

        bootstrap_admin(ws)
        return ws


# --------------------------------------------------------------------------- Laufzeit


class Runtime:
    def __init__(
        self,
        config: TmsConfig | None = None,
        day: date | None = None,
        persistence: Persistence | None = None,
    ) -> None:
        self.config = config or load_config()
        self.demo = DemoManager(self.config, day)
        self.live = LiveManager(self.config, persistence)

    def snapshot(self, sid: str = "default-sandbox-0000") -> Snapshot:
        """Standard-Sandbox (Kompatibilität, Tests)."""
        return self.demo.sandbox(sid)[1].snapshot()

    def prewarm(self) -> None:
        threading.Thread(target=self.demo.base, name="tms-prewarm", daemon=True).start()


_runtime: Runtime | None = None


def get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = Runtime()
    return _runtime


def set_runtime(runtime: Runtime | None) -> None:
    """Für Tests: eigene Laufzeit (fester Tag, eigene Konfiguration) einsetzen."""
    global _runtime
    _runtime = runtime


def at_offset(snapshot: Snapshot, minutes: float) -> datetime:
    return snapshot.now + timedelta(minutes=minutes)
