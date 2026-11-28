"""Zugangsschutz (gemeinsames Passwort) und Ratenbegrenzung für den öffentlichen Betrieb.

Jede Optimierung löst kostenpflichtige Anfragen an die Google Routes API aus. Der Schutz
begrenzt deshalb den Zugang (Passwort) und die Anfragerate (je Client und je Tag).

Konfiguration über Umgebungsvariablen:
    APP_PASSWORD           leer = kein Passwort (lokale Entwicklung)
    RATE_LIMIT_PER_MINUTE  Optimierungen je Client-IP und Minute (Standard 10, 0 = aus)
    DAILY_REQUEST_LIMIT    Optimierungen je Tag und Instanz insgesamt (Standard 500, 0 = aus)

Die Zähler liegen im Arbeitsspeicher einer Instanz. Für eine wirksame Obergrenze ist der
Dienst mit genau einer Instanz zu betreiben (Cloud Run: --max-instances 1).
"""

from __future__ import annotations

import hmac
import os
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from fastapi import HTTPException, Request

PASSWORD_HEADER = "X-App-Password"


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def password_required() -> bool:
    return bool(os.getenv("APP_PASSWORD"))


def check_password(request: Request) -> None:
    expected = os.getenv("APP_PASSWORD", "")
    if not expected:
        return
    given = request.headers.get(PASSWORD_HEADER, "")
    # Vergleich in konstanter Zeit gegen Timing-Angriffe
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Zugangspasswort fehlt oder ist falsch.")


def client_ip(request: Request) -> str:
    """Erste Adresse aus X-Forwarded-For (vom Frontend-Proxy gesetzt), sonst Socket-Adresse."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unbekannt"


class RateLimiter:
    """Gleitendes Zeitfenster je Schlüssel plus globale Tagesobergrenze."""

    def __init__(self, clock=time.monotonic, today=lambda: datetime.now(UTC).date()) -> None:
        self._clock = clock
        self._today = today
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._day = today()
        self._day_count = 0
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._day = self._today()
            self._day_count = 0

    def check(self, key: str, per_minute: int, per_day: int) -> None:
        with self._lock:
            today = self._today()
            if today != self._day:
                self._day, self._day_count = today, 0
            if per_day and self._day_count >= per_day:
                raise HTTPException(
                    status_code=429,
                    detail="Tageskontingent an Optimierungen ist ausgeschöpft.",
                )
            if per_minute:
                now = self._clock()
                hits = self._hits[key]
                while hits and now - hits[0] >= 60.0:
                    hits.popleft()
                if len(hits) >= per_minute:
                    retry = max(1, int(60.0 - (now - hits[0])) + 1)
                    raise HTTPException(
                        status_code=429,
                        detail=f"Zu viele Anfragen. Bitte in {retry} s erneut versuchen.",
                        headers={"Retry-After": str(retry)},
                    )
                hits.append(now)
            self._day_count += 1


limiter = RateLimiter()
auth_limiter = RateLimiter()
autocomplete_limiter = RateLimiter()


def guard(request: Request) -> None:
    """FastAPI-Abhängigkeit für kostenpflichtige Endpunkte: erst Passwort, dann Rate."""
    check_password(request)
    limiter.check(
        client_ip(request),
        per_minute=_int_env("RATE_LIMIT_PER_MINUTE", 10),
        per_day=_int_env("DAILY_REQUEST_LIMIT", 300),
    )


def guard_auth_check(request: Request) -> None:
    """Passwortprüfung ohne Verbrauch des Tageskontingents, gegen Durchprobieren begrenzt."""
    auth_limiter.check(client_ip(request), per_minute=10, per_day=0)
    check_password(request)


def guard_autocomplete(request: Request) -> None:
    """Adressvorschläge: Passwort und großzügigere Rate (Tippen erzeugt mehrere Anfragen)."""
    check_password(request)
    autocomplete_limiter.check(client_ip(request), per_minute=60, per_day=0)
