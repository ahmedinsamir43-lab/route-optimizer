"""Adresssuche für Stammdaten und Aufträge – ohne kostenpflichtige Anbieter.

1. **Ortsverzeichnis** (offline): Stadtzentren aus den Referenzdaten. Wird für den
   CSV-Import und als Rückfall verwendet (Genauigkeit: Stadtzentrum).
2. **OpenStreetMap Nominatim** (optional, ``TMS_GEOCODER=nominatim``): öffentliche,
   kostenfreie Adresssuche. Nutzungsrichtlinie: höchstens eine Anfrage je Sekunde,
   aussagekräftiger User-Agent, Zwischenspeicherung, keine Massenabfragen; Daten
   © OpenStreetMap-Mitwirkende, ODbL. Es werden nur Suchbegriffe übertragen, keine
   personenbezogenen Daten. Einzelabfragen nur auf ausdrückliche Suche im Formular.

Koordinaten können in allen Formularen auch manuell eingetragen werden.
"""

from __future__ import annotations

import json
import os
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from functools import lru_cache

from .reference_data import DEPOTS, all_places

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "tms-demo-geocoder/1.0 (open-source TMS; contact via repository)"
ATTRIBUTION = "© OpenStreetMap-Mitwirkende (ODbL)"
_lock = threading.Lock()
_last_call = 0.0


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


@lru_cache(maxsize=1)
def _gazetteer() -> dict[str, tuple[str, float, float]]:
    out: dict[str, tuple[str, float, float]] = {}
    for name, lat, lng in all_places():
        out.setdefault(_norm(name), (name, lat, lng))
    for _, city, lat, lng, _ in DEPOTS.values():
        out.setdefault(_norm(city), (city, lat, lng))
    return out


def lookup_city(city: str) -> tuple[str, float, float] | None:
    """Stadtzentrum aus dem Ortsverzeichnis (exakt, sonst eindeutiger Präfix)."""
    key = _norm(city)
    if not key:
        return None
    gaz = _gazetteer()
    if key in gaz:
        return gaz[key]
    matches = [v for k, v in gaz.items() if k.startswith(key)]
    return matches[0] if len(matches) == 1 else None


def search_gazetteer(query: str, limit: int = 8) -> list[dict[str, object]]:
    key = _norm(query)
    if len(key) < 2:
        return []
    out = []
    for k, (name, lat, lng) in _gazetteer().items():
        if key in k:
            out.append(
                {
                    "label": f"{name} (Stadtzentrum)",
                    "address": "",
                    "city": name,
                    "lat": lat,
                    "lng": lng,
                    "precision": "city",
                    "source": "Ortsverzeichnis",
                }
            )
    out.sort(key=lambda r: (not _norm(str(r["city"])).startswith(key), str(r["city"])))
    return out[:limit]


def nominatim_enabled() -> bool:
    return os.getenv("TMS_GEOCODER", "nominatim").strip().lower() == "nominatim"


@lru_cache(maxsize=512)
def _nominatim(query: str, limit: int) -> tuple[dict[str, object], ...]:
    global _last_call
    with _lock:
        wait = 1.0 - (time.monotonic() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()
        params = urllib.parse.urlencode(
            {
                "q": query,
                "format": "jsonv2",
                "addressdetails": 1,
                "limit": limit,
                "countrycodes": "de,at,ch,nl,be,lu,fr,pl,cz,dk",
            }
        )
        req = urllib.request.Request(
            f"{NOMINATIM_URL}?{params}",
            headers={"User-Agent": USER_AGENT, "Accept-Language": "de"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:  # noqa: S310 (feste HTTPS-URL)
            data = json.loads(resp.read().decode("utf-8"))
    results = []
    for item in data:
        addr = item.get("address", {})
        city = (
            addr.get("city")
            or addr.get("town")
            or addr.get("village")
            or addr.get("municipality")
            or ""
        )
        street = " ".join(p for p in (addr.get("road"), addr.get("house_number")) if p)
        postcode = addr.get("postcode", "")
        address = ", ".join(p for p in (street, f"{postcode} {city}".strip()) if p)
        results.append(
            {
                "label": item.get("display_name", address),
                "address": address,
                "city": city,
                "lat": float(item["lat"]),
                "lng": float(item["lon"]),
                "precision": "address" if street else "place",
                "source": "OpenStreetMap Nominatim",
            }
        )
    return tuple(results)


def search(query: str, limit: int = 6) -> dict[str, object]:
    query = " ".join(query.split())[:160]
    results: list[dict[str, object]] = []
    error = None
    if nominatim_enabled() and len(query) >= 4:
        try:
            results = list(_nominatim(query, limit))
        except (OSError, ValueError) as exc:
            error = f"Adresssuche nicht erreichbar ({type(exc).__name__}); Ortsverzeichnis genutzt"
    if not results:
        results = search_gazetteer(query, limit)
    return {
        "results": results,
        "attribution": ATTRIBUTION
        if any(r["source"] != "Ortsverzeichnis" for r in results)
        else None,
        "error": error,
    }
