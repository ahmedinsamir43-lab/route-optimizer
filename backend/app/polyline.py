"""Dekodierung von Encoded Polylines (Google-Polyline-Algorithmus, Präzision 1e-5)."""

from __future__ import annotations

from .models import LatLng


def decode_polyline(encoded: str, precision: int = 5) -> list[LatLng]:
    factor = 10**precision
    points: list[LatLng] = []
    index = lat = lng = 0
    length = len(encoded)
    while index < length:
        deltas: list[int] = []
        for _ in range(2):
            shift = result = 0
            while True:
                if index >= length:
                    return points  # abgeschnittene Eingabe: bis hierher gültig
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lng += deltas[1]
        points.append(LatLng(lat=lat / factor, lng=lng / factor))
    return points
