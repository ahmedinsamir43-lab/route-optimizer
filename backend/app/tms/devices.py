"""Verbindungsstatus der Fahrergeräte (Fahrer-App im Browser oder Android-App).

Die Fahrer-App fragt ihre Touren alle 20 s ab und sendet während der Tour Positionen. Jede
Anfrage einer Fahrersitzung aktualisiert hier „zuletzt gesehen“; Positionsmeldungen zusätzlich
„letzte Position“. Die Angaben liegen nur im Arbeitsspeicher des Arbeitsbereichs (eine
Backend-Instanz) und beziehen sich auf die reale Uhrzeit, nicht auf die Simulationsuhr: Sie
beschreiben die technische Verbindung, nicht den Tourfortschritt. Nach einem Neustart des
Servers sind sie leer, bis sich das Gerät wieder meldet.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime

from ..timeplan import LOCAL_TZ

# Abfrageintervall der App 20 s → nach 90 s ohne Anfrage gilt das Gerät als nicht verbunden
ONLINE_SECONDS = 90
# bis 15 min: „zuletzt aktiv vor …“ (z. B. App im Hintergrund, Funkloch)
IDLE_SECONDS = 900
# Positionen höchstens alle 30 s; die Android-App meldet bei Stillstand seltener
GPS_FRESH_SECONDS = 180

CLIENTS = {"android-app": "android", "browser": "browser"}


@dataclass
class DeviceSeen:
    driver_id: str
    client: str = "unknown"
    paired_at: datetime | None = None
    last_seen: datetime | None = None
    last_position_at: datetime | None = None
    last_position_source: str | None = None
    # letzter Gerätestandort (Standortfreigabe in der Fahrer-App, auch ohne laufende Tour)
    lat: float | None = None
    lng: float | None = None
    accuracy_m: float | None = None
    # Standortanfrage der Disposition, bis das Gerät eine Position sendet
    location_requested_at: datetime | None = None


def client_kind(header: str | None) -> str:
    """Wert des Headers ``X-TMS-Client`` → ``android`` | ``browser`` | ``unknown``."""
    return CLIENTS.get((header or "").strip().lower(), "unknown")


class DeviceRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_driver: dict[str, DeviceSeen] = {}

    def seen(
        self,
        driver_id: str,
        client: str,
        *,
        paired: bool = False,
        position_source: str | None = None,
        position: tuple[float, float, float | None] | None = None,
        now: datetime | None = None,
    ) -> None:
        at = now or datetime.now(LOCAL_TZ)
        with self._lock:
            dev = self._by_driver.get(driver_id)
            if dev is None or paired:
                # Neue Kopplung ersetzt das bisher bekannte Gerät
                dev = DeviceSeen(driver_id=driver_id)
                self._by_driver[driver_id] = dev
            if paired:
                dev.paired_at = at
            if client != "unknown":
                dev.client = client
            dev.last_seen = at
            if position_source is not None:
                dev.last_position_at = at
                dev.last_position_source = position_source
            if position is not None:
                dev.lat, dev.lng, dev.accuracy_m = position
                dev.location_requested_at = None

    def request_location(self, driver_id: str, now: datetime | None = None) -> datetime:
        """Standortanfrage der Disposition vormerken (das Gerät fragt sie mit ab)."""
        at = now or datetime.now(LOCAL_TZ)
        with self._lock:
            dev = self._by_driver.setdefault(driver_id, DeviceSeen(driver_id=driver_id))
            dev.location_requested_at = at
        return at

    def location_request(self, driver_id: str) -> datetime | None:
        with self._lock:
            dev = self._by_driver.get(driver_id)
            if dev is None or dev.location_requested_at is None:
                return None
            if (datetime.now(LOCAL_TZ) - dev.location_requested_at).total_seconds() > IDLE_SECONDS:
                dev.location_requested_at = None  # unbeantwortet verfallen
            return dev.location_requested_at

    def forget(self, driver_id: str) -> None:
        with self._lock:
            self._by_driver.pop(driver_id, None)

    def view(self, driver_id: str, now: datetime | None = None) -> dict[str, object] | None:
        at = now or datetime.now(LOCAL_TZ)
        with self._lock:
            dev = self._by_driver.get(driver_id)
            if dev is None or dev.last_seen is None:
                return None
            seen_ago = max(0, round((at - dev.last_seen).total_seconds()))
            gps_ago = (
                max(0, round((at - dev.last_position_at).total_seconds()))
                if dev.last_position_at
                else None
            )
            state = (
                "online"
                if seen_ago <= ONLINE_SECONDS
                else "idle"
                if seen_ago <= IDLE_SECONDS
                else "offline"
            )
            return {
                "client": dev.client,
                "paired_at": dev.paired_at.isoformat() if dev.paired_at else None,
                "paired_seconds_ago": (
                    max(0, round((at - dev.paired_at).total_seconds())) if dev.paired_at else None
                ),
                "last_seen": dev.last_seen.isoformat(),
                "seen_seconds_ago": seen_ago,
                "state": state,
                "gps_seconds_ago": gps_ago,
                "gps_source": dev.last_position_source,
                "gps_active": gps_ago is not None and gps_ago <= GPS_FRESH_SECONDS,
                "position": (
                    {
                        "lat": dev.lat,
                        "lng": dev.lng,
                        "accuracy_m": dev.accuracy_m,
                        "at": dev.last_position_at.isoformat() if dev.last_position_at else None,
                    }
                    if dev.lat is not None and dev.lng is not None
                    else None
                ),
                "location_requested_at": (
                    dev.location_requested_at.isoformat() if dev.location_requested_at else None
                ),
            }
