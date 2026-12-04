"""Datenquelle und Simulationsuhr des TMS.

Demomodus: Die Simulationszeit beginnt beim Prozessstart am Demotag um 10:30 Uhr und läuft
mit der eingestellten Geschwindigkeit. Nach 19:30 Uhr Simulationszeit beginnt der Tag
erneut (Zurücksetzen). So zeigt die Plattform zu jeder realen Uhrzeit einen laufenden
Betriebstag. Start, Pause, Geschwindigkeit und Zurücksetzen sind vorbereitet (Phase 3:
Bedienelemente im Frontend).

Produktivbetrieb: vorgesehen über ein Repository mit persistenter Datenbank (Phase 2);
die API-Schicht arbeitet nur gegen ``Runtime.snapshot()`` und ist davon unabhängig.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from ..timeplan import LOCAL_TZ
from .config import TmsConfig, load_config
from .demo import SIM_DAY_START, Dataset, build_demo_dataset, local_dt

SIM_DAY_END = time(19, 30)


class SimClock:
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
            if sim > local_dt(self.day, SIM_DAY_END):
                self._anchor_real = datetime.now(LOCAL_TZ)
                self._anchor_sim = local_dt(self.day, SIM_DAY_START)
                sim = self._anchor_sim
            return sim

    def _rebase(self) -> None:
        current = self.now()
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

    def set_time(self, moment: datetime) -> None:
        self._anchor_real = datetime.now(LOCAL_TZ)
        self._anchor_sim = moment


@dataclass
class Snapshot:
    dataset: Dataset
    now: datetime
    clock: SimClock
    config: TmsConfig


class Runtime:
    def __init__(self, config: TmsConfig | None = None, day: date | None = None) -> None:
        self.config = config or load_config()
        self._fixed_day = day
        self._dataset: Dataset | None = None
        self._clock: SimClock | None = None
        self._lock = threading.Lock()

    def _today(self) -> date:
        return self._fixed_day or datetime.now(LOCAL_TZ).date()

    def snapshot(self) -> Snapshot:
        with self._lock:
            day = self._today()
            if self._dataset is None or self._dataset.day != day:
                self._dataset = build_demo_dataset(day, self.config)
                self._clock = SimClock(day)
            assert self._clock is not None
            return Snapshot(self._dataset, self._clock.now(), self._clock, self.config)

    def prewarm(self) -> None:
        threading.Thread(target=self.snapshot, name="tms-prewarm", daemon=True).start()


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
