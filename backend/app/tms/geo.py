"""Geometrie ohne externe Dienste: Großkreisdistanz, Interpolation, nächstgelegener Ort."""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def lerp(a: tuple[float, float], b: tuple[float, float], share: float) -> tuple[float, float]:
    share = min(1.0, max(0.0, share))
    return (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)


def offset_midpoint(
    a: tuple[float, float], b: tuple[float, float], km: float
) -> tuple[float, float]:
    """Punkt senkrecht zur Mitte der Strecke a-b (für simulierte Routenabweichungen)."""
    mid = lerp(a, b, 0.5)
    dlat, dlng = b[0] - a[0], b[1] - a[1]
    norm = math.hypot(dlat, dlng) or 1.0
    deg = km / 111.0
    return (mid[0] - dlng / norm * deg, mid[1] + dlat / norm * deg)


def nearest(lat: float, lng: float, places: list[tuple[str, float, float]]) -> tuple[str, float]:
    best = min(places, key=lambda p: haversine_km(lat, lng, p[1], p[2]))
    return best[0], haversine_km(lat, lng, best[1], best[2])
