"""Erzeugung von Google-Maps-Links (Maps URLs, Aktion ``dir``) für die Navigation."""

from __future__ import annotations

from urllib.parse import urlencode

from .models import Stop

BASE_URL = "https://www.google.com/maps/dir/"
# Google Maps URLs verarbeiten je Link nur eine begrenzte Zahl an Wegpunkten
# (Annahme: 9, siehe README). Längere Touren werden in aufeinanderfolgende Links geteilt.
MAX_WAYPOINTS_PER_LINK = 9


def _link(stops: list[Stop]) -> str:
    origin, destination, waypoints = stops[0], stops[-1], stops[1:-1]
    params: dict[str, str] = {
        "api": "1",
        "origin": origin.address,
        "destination": destination.address,
        "travelmode": "driving",
    }
    if waypoints:
        params["waypoints"] = "|".join(s.address for s in waypoints)
    if origin.place_id:
        params["origin_place_id"] = origin.place_id
    if destination.place_id:
        params["destination_place_id"] = destination.place_id
    if waypoints and all(s.place_id for s in waypoints):
        params["waypoint_place_ids"] = "|".join(s.place_id or "" for s in waypoints)
    return BASE_URL + "?" + urlencode(params)


def build_maps_urls(
    ordered_stops: list[Stop], max_waypoints: int = MAX_WAYPOINTS_PER_LINK
) -> list[str]:
    """Teilt die Tour in Links mit höchstens ``max_waypoints`` Zwischenzielen.

    Aufeinanderfolgende Links überlappen im Übergabepunkt (Ziel n = Start n+1).
    """
    if len(ordered_stops) < 2:
        return []
    chunk = max_waypoints + 1  # Abschnitte je Link
    urls: list[str] = []
    start = 0
    while start < len(ordered_stops) - 1:
        end = min(start + chunk, len(ordered_stops) - 1)
        urls.append(_link(ordered_stops[start : end + 1]))
        start = end
    return urls
