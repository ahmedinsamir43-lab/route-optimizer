"use client";

import "leaflet/dist/leaflet.css";

import type * as Leaflet from "leaflet";
import { useEffect, useRef } from "react";

import { useTheme } from "@/lib/theme";
import type { OptimizeResponse } from "@/lib/types";
import {
  ALTERNATIVE_COLOR,
  DEFAULT_CENTER,
  MapLegend,
  PRIMARY_COLOR,
  markerColor,
  visibleMarkers,
} from "./MapLegend";

const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende';

function escapeHtml(text: string): string {
  return text.replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c,
  );
}

/**
 * Kartenansicht ohne Google-Schlüssel: OpenStreetMap-Kacheln mit Leaflet.
 * Zeigt dieselben Routen (Polylinien aus der Routes API) und nummerierten Stopps wie die
 * Google-Karte. Leaflet wird erst im Browser geladen, da es beim Import auf window zugreift.
 */
export function OsmRouteMap({
  result,
  roundTrip,
  note,
}: {
  result: OptimizeResponse | null;
  roundTrip: boolean;
  note?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Leaflet.Map | null>(null);
  const layerRef = useRef<Leaflet.LayerGroup | null>(null);
  const leafletRef = useRef<typeof Leaflet | null>(null);
  const theme = useTheme();

  // Karte einmalig erzeugen
  useEffect(() => {
    let cancelled = false;
    let observer: ResizeObserver | null = null;
    void import("leaflet").then((L) => {
      if (cancelled || !containerRef.current || mapRef.current) return;
      leafletRef.current = L;
      const map = L.map(containerRef.current, { zoomControl: true }).setView(
        [DEFAULT_CENTER.lat, DEFAULT_CENTER.lng],
        6,
      );
      L.tileLayer(TILE_URL, { maxZoom: 19, attribution: ATTRIBUTION }).addTo(map);
      map.attributionControl.setPrefix(false);
      layerRef.current = L.layerGroup().addTo(map);
      mapRef.current = map;
      // Bei Größenänderung des Containers (Fenster, Layout) Kartenausschnitt neu berechnen
      observer = new ResizeObserver(() => map.invalidateSize());
      observer.observe(containerRef.current);
      // Erstzeichnung, falls bereits ein Ergebnis vorliegt
      containerRef.current.dispatchEvent(new Event("osm-ready"));
    });
    return () => {
      cancelled = true;
      observer?.disconnect();
      mapRef.current?.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, []);

  // Routen und Marker zeichnen
  useEffect(() => {
    const container = containerRef.current;
    const draw = () => {
      const L = leafletRef.current;
      const map = mapRef.current;
      const layer = layerRef.current;
      if (!L || !map || !layer) return;
      layer.clearLayers();
      if (!result) return;

      const bounds = L.latLngBounds([]);
      const alt = result.alternative_route;
      if (alt && alt.differs_from_primary && alt.path.length > 1) {
        L.polyline(
          alt.path.map((p) => [p.lat, p.lng] as [number, number]),
          { color: ALTERNATIVE_COLOR, weight: 4, opacity: 0.9, dashArray: "8 10" },
        ).addTo(layer);
      }
      const primary = result.primary_route;
      if (primary && primary.path.length > 1) {
        const line = L.polyline(
          primary.path.map((p) => [p.lat, p.lng] as [number, number]),
          { color: PRIMARY_COLOR, weight: 5, opacity: 0.9 },
        ).addTo(layer);
        bounds.extend(line.getBounds());
      }

      const markers = visibleMarkers(result, roundTrip);
      markers.forEach((s, i) => {
        if (!s.location) return;
        const color = markerColor(i, markers.length, roundTrip);
        const icon = L.divIcon({
          className: "",
          iconSize: [28, 28],
          iconAnchor: [14, 14],
          html: `<span style="display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:9999px;border:2px solid #fff;background:${color};color:#fff;font:700 12px/1 system-ui,sans-serif;box-shadow:0 1px 4px rgba(0,0,0,.4)">${s.position}</span>`,
        });
        L.marker([s.location.lat, s.location.lng], {
          icon,
          title: `${s.position}. ${s.address}`,
          zIndexOffset: 100 + i,
        })
          .bindTooltip(escapeHtml(`${s.position}. ${s.address}`))
          .addTo(layer);
        bounds.extend([s.location.lat, s.location.lng]);
      });

      if (bounds.isValid()) map.fitBounds(bounds, { padding: [40, 40] });
    };

    draw();
    container?.addEventListener("osm-ready", draw);
    return () => container?.removeEventListener("osm-ready", draw);
  }, [result, roundTrip]);

  return (
    <div
      className="relative h-full min-h-[320px] w-full overflow-hidden rounded-xl border border-line lg:min-h-0"
      data-map-theme={theme}
    >
      <div
        ref={containerRef}
        className="osm-map absolute inset-0"
        role="region"
        aria-label="Karte mit optimierter Route"
      />
      <MapLegend result={result} note={note} />
    </div>
  );
}
