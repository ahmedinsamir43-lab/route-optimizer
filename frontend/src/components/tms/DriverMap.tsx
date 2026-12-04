"use client";

import "leaflet/dist/leaflet.css";

import type * as Leaflet from "leaflet";
import { Crosshair, Maximize2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { getTileProvider } from "@/lib/maps/provider";
import { TONE_HEX } from "@/lib/tms/status";
import type { DriverStop } from "@/lib/tms/types";

function escapeHtml(text: string): string {
  return text.replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c,
  );
}

function stopColor(stop: DriverStop, current: boolean): string {
  if (stop.exec_status === "failed") return TONE_HEX.bad;
  if (stop.exec_status === "done" || stop.exec_status === "transferred") return TONE_HEX.good;
  if (current) return TONE_HEX.accent;
  return "#64748b";
}

function stopIcon(L: typeof Leaflet, stop: DriverStop, label: string, current: boolean) {
  const color = stopColor(stop, current);
  const size = current ? 32 : 24;
  const depot = stop.kind !== "delivery";
  const filled = current || stop.exec_status !== "open";
  return L.divIcon({
    className: "",
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    html: `<span style="display:flex;align-items:center;justify-content:center;width:${size}px;height:${size}px;border-radius:${depot ? "8px" : "9999px"};border:2px solid ${filled ? "#fff" : color};background:${filled ? color : "#0f172a"};color:#fff;font:700 ${current ? 13 : 11}px/1 Inter Variable,system-ui,sans-serif;box-shadow:0 2px 6px rgba(0,0,0,.45)">${escapeHtml(label)}</span>`,
  });
}

function positionIcon(L: typeof Leaflet) {
  return L.divIcon({
    className: "",
    iconSize: [22, 22],
    iconAnchor: [11, 11],
    html: `<span style="position:relative;display:block;width:22px;height:22px">
      <span class="fleet-marker-pulse" style="position:absolute;inset:0;border-radius:9999px;background:${TONE_HEX.accent}"></span>
      <span style="position:absolute;inset:4px;border-radius:9999px;background:${TONE_HEX.accent};border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.5)"></span>
    </span>`,
  });
}

export interface DriverMapProps {
  stops: DriverStop[];
  currentId: string | null;
  /** Eigene Position [lat, lng] (GPS des Geräts) */
  position: [number, number] | null;
  onSelectStop?: (id: string) => void;
}

/**
 * Tourkarte der Fahrer-App: nummerierte Stopps in Fahrreihenfolge, Verbindung als
 * Luftlinie (Reihenfolge, nicht straßengenau) und eigene Position. Die Zielführung
 * übernimmt die Navigations-App (Schaltfläche „Navigation starten“).
 */
export function DriverMap({ stops, currentId, position, onSelectStop }: DriverMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Leaflet.Map | null>(null);
  const layerRef = useRef<Leaflet.LayerGroup | null>(null);
  const posRef = useRef<Leaflet.Marker | null>(null);
  const leafletRef = useRef<typeof Leaflet | null>(null);
  const [ready, setReady] = useState(false);
  const [follow, setFollow] = useState(false);
  const fitted = useRef(false);
  const provider = getTileProvider("osm");

  useEffect(() => {
    let cancelled = false;
    void import("leaflet").then((L) => {
      if (cancelled || !containerRef.current || mapRef.current) return;
      leafletRef.current = L;
      const map = L.map(containerRef.current, { zoomControl: true }).setView([51.1, 10.0], 6);
      L.tileLayer(provider.tileUrl, {
        maxZoom: provider.maxZoom,
        attribution: provider.attribution,
      }).addTo(map);
      map.attributionControl.setPrefix(false);
      layerRef.current = L.layerGroup().addTo(map);
      mapRef.current = map;
      map.on("dragstart", () => setFollow(false));
      const observer = new ResizeObserver(() => map.invalidateSize());
      observer.observe(containerRef.current);
      (map as Leaflet.Map & { _observer?: ResizeObserver })._observer = observer;
      setReady(true);
    });
    return () => {
      cancelled = true;
      const map = mapRef.current as (Leaflet.Map & { _observer?: ResizeObserver }) | null;
      map?._observer?.disconnect();
      map?.remove();
      mapRef.current = null;
      layerRef.current = null;
      posRef.current = null;
    };
  }, [provider.tileUrl, provider.maxZoom, provider.attribution]);

  // Stopps und Reihenfolge
  useEffect(() => {
    const L = leafletRef.current;
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!ready || !L || !map || !layer) return;
    layer.clearLayers();
    const coords = stops.map((s) => [s.lat, s.lng] as [number, number]);
    const currentIdx = stops.findIndex((s) => s.id === currentId);
    const doneUpTo = currentIdx === -1 ? stops.length : currentIdx;
    if (doneUpTo > 0) {
      L.polyline(coords.slice(0, doneUpTo + 1), {
        color: TONE_HEX.good,
        weight: 3,
        opacity: 0.7,
      }).addTo(layer);
    }
    if (currentIdx !== -1) {
      L.polyline(coords.slice(Math.max(0, currentIdx - 1)), {
        color: TONE_HEX.accent,
        weight: 3,
        opacity: 0.85,
        dashArray: "6 6",
      }).addTo(layer);
    }
    let n = 0;
    stops.forEach((s) => {
      const isDelivery = s.kind === "delivery";
      if (isDelivery) n += 1;
      const label = isDelivery ? String(n) : s.kind === "transfer" ? "U" : "D";
      const current = s.id === currentId;
      L.marker([s.lat, s.lng], {
        icon: stopIcon(L, s, label, current),
        zIndexOffset: current ? 400 : isDelivery ? 100 : 50,
        keyboard: true,
        title: s.name,
      })
        .bindTooltip(
          `${escapeHtml(label === "D" ? "Depot" : `Stopp ${label}`)}: ${escapeHtml(s.name)}<br/>${escapeHtml(s.city)}`,
        )
        .on("click", () => onSelectStop?.(s.id))
        .addTo(layer);
    });
    if (!fitted.current && coords.length) {
      fitted.current = true;
      map.fitBounds(L.latLngBounds(coords).pad(0.15), { maxZoom: 13 });
    }
  }, [ready, stops, currentId, onSelectStop]);

  // Eigene Position
  useEffect(() => {
    const L = leafletRef.current;
    const map = mapRef.current;
    if (!ready || !L || !map) return;
    if (!position) {
      posRef.current?.remove();
      posRef.current = null;
      return;
    }
    if (!posRef.current) {
      posRef.current = L.marker(position, {
        icon: positionIcon(L),
        zIndexOffset: 1000,
        title: "Eigene Position",
      }).addTo(map);
    } else {
      posRef.current.setLatLng(position);
    }
    if (follow) map.setView(position, Math.max(map.getZoom(), 14));
  }, [ready, position, follow]);

  const fitAll = () => {
    const L = leafletRef.current;
    const map = mapRef.current;
    if (!L || !map || !stops.length) return;
    setFollow(false);
    const pts = stops.map((s) => [s.lat, s.lng] as [number, number]);
    if (position) pts.push(position);
    map.fitBounds(L.latLngBounds(pts).pad(0.15), { maxZoom: 14 });
  };

  return (
    <div className="relative h-[55dvh] min-h-[320px] overflow-hidden rounded-2xl border border-line">
      <div
        ref={containerRef}
        className="osm-map h-full w-full"
        role="region"
        aria-label="Tourkarte mit Stopps und eigener Position"
      />
      <div className="absolute right-2 bottom-6 z-[500] flex flex-col gap-2">
        <button
          type="button"
          onClick={fitAll}
          aria-label="Ganze Tour anzeigen"
          className="flex h-10 w-10 items-center justify-center rounded-xl border border-line bg-surface text-fg shadow-card"
        >
          <Maximize2 className="h-4 w-4" aria-hidden />
        </button>
        <button
          type="button"
          disabled={!position}
          onClick={() => {
            setFollow(true);
            if (position) mapRef.current?.setView(position, 15);
          }}
          aria-label="Auf eigene Position zentrieren"
          aria-pressed={follow}
          className={`flex h-10 w-10 items-center justify-center rounded-xl border shadow-card disabled:opacity-40 ${follow ? "border-accent bg-accent-soft text-accent-text" : "border-line bg-surface text-fg"}`}
        >
          <Crosshair className="h-4 w-4" aria-hidden />
        </button>
      </div>
      {!position && (
        <p className="absolute top-2 left-1/2 z-[500] -translate-x-1/2 rounded-lg bg-surface/90 px-2 py-1 text-[11px] text-fg-muted shadow-card">
          Eigene Position: Standortübertragung einschalten
        </p>
      )}
    </div>
  );
}
