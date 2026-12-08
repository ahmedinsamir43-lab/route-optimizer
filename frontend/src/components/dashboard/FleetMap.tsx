"use client";

import "leaflet/dist/leaflet.css";

import type * as Leaflet from "leaflet";
import { Crosshair, Filter } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { statusLabel } from "@/i18n";
import { getTileProvider } from "@/lib/maps/provider";
import { ago, fmt } from "@/lib/tms/format";
import { TONE_HEX, liveTone } from "@/lib/tms/status";
import type { Depot, LiveState, TourRow, VehicleRow } from "@/lib/tms/types";

const STATE_FILTERS: { value: LiveState; label: string }[] = [
  { value: "en_route", label: "Unterwegs" },
  { value: "risk", label: "Risiko" },
  { value: "critical", label: "Kritisch" },
  { value: "no_signal", label: "Kein Signal" },
  { value: "on_time", label: "Abgeschlossen" },
  { value: "planned", label: "Geplant" },
];

function escapeHtml(text: string): string {
  return text.replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c,
  );
}

function vehicleIcon(
  L: typeof Leaflet,
  color: string,
  label: string,
  selected: boolean,
  pulse: boolean,
) {
  const size = selected ? 34 : 26;
  return L.divIcon({
    className: "",
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
    html: `<span style="position:relative;display:flex;align-items:center;justify-content:center;width:${size}px;height:${size}px">
      ${pulse ? `<span class="fleet-marker-pulse" style="position:absolute;inset:0;border-radius:9999px;background:${color}"></span>` : ""}
      <span style="position:relative;display:flex;align-items:center;justify-content:center;width:${size}px;height:${size}px;border-radius:9999px;background:${color};border:2px solid ${selected ? "#fff" : "rgba(255,255,255,.85)"};box-shadow:0 2px 8px rgba(0,0,0,.45)">
        <svg width="${selected ? 16 : 13}" height="${selected ? 16 : 13}" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/><path d="M15 18H9"/><path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14"/><circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/></svg>
      </span>
      ${selected ? `<span style="position:absolute;top:${size + 2}px;left:50%;transform:translateX(-50%);white-space:nowrap;font:600 11px/1.2 Inter Variable,system-ui,sans-serif;color:#fff;background:rgba(8,11,20,.85);padding:2px 6px;border-radius:6px">${escapeHtml(label)}</span>` : ""}
    </span>`,
  });
}

function stopIcon(L: typeof Leaflet, text: string, state: string, windowState: string | null) {
  const done = state === "done";
  const color =
    windowState === "late"
      ? TONE_HEX.bad
      : windowState === "risk"
        ? TONE_HEX.warn
        : done
          ? TONE_HEX.good
          : "#94a3b8";
  return L.divIcon({
    className: "",
    iconSize: [20, 20],
    iconAnchor: [10, 10],
    html: `<span style="display:flex;align-items:center;justify-content:center;width:20px;height:20px;border-radius:9999px;border:2px solid ${color};background:${done ? color : "#0f172a"};color:#fff;font:700 10px/1 Inter Variable,system-ui,sans-serif">${escapeHtml(text)}</span>`,
  });
}

function phoneIcon(L: typeof Leaflet, fresh: boolean) {
  const color = fresh ? "#0ea5e9" : "#64748b";
  return L.divIcon({
    className: "",
    iconSize: [24, 24],
    iconAnchor: [12, 12],
    html: `<span style="display:flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:9999px;background:${color};border:2px solid #fff;box-shadow:0 2px 8px rgba(0,0,0,.45)"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="2" width="14" height="20" rx="2"/><path d="M12 18h.01"/></svg></span>`,
  });
}

/** Gerätestandort eines Fahrers ohne laufende Tour (Standortfreigabe der Fahrer-App). */
export interface DevicePoint {
  driverId: string;
  name: string;
  lat: number;
  lng: number;
  accuracy_m: number | null;
  at: string | null;
  fresh: boolean;
}

function depotIcon(L: typeof Leaflet, idle: number) {
  return L.divIcon({
    className: "",
    iconSize: [26, 26],
    iconAnchor: [13, 13],
    html: `<span style="display:flex;align-items:center;justify-content:center;width:26px;height:26px;border-radius:8px;background:#1f2a40;border:1.5px solid #8b5cf6;color:#c4b5fd;font:700 10px/1 Inter Variable,system-ui,sans-serif;box-shadow:0 2px 6px rgba(0,0,0,.4)">${idle}</span>`,
  });
}

export interface FleetMapProps {
  tours: TourRow[];
  vehicles: VehicleRow[];
  depots: Depot[];
  now: string;
  selectedTourId: string | null;
  onSelectTour: (id: string | null) => void;
  height?: string;
  devices?: DevicePoint[];
  onSelectDevice?: (driverId: string) => void;
}

/**
 * Live-Flottenkarte (Leaflet, Kachelanbieter über ``getTileProvider``).
 * Zeigt Fahrzeuge in Statusfarben, geplante (gestrichelt) und gefahrene (durchgezogen)
 * Strecken, Stopps der ausgewählten Tour und Depots mit Anzahl verfügbarer Fahrzeuge.
 * Routen sind im Demobetrieb schematisch (Luftlinie), nicht straßengenau.
 */
const EMPTY_DEVICES: DevicePoint[] = [];

export function FleetMap({
  tours,
  vehicles,
  depots,
  now,
  selectedTourId,
  onSelectTour,
  height = "h-[460px]",
  devices = EMPTY_DEVICES,
  onSelectDevice,
}: FleetMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<Leaflet.Map | null>(null);
  const layerRef = useRef<Leaflet.LayerGroup | null>(null);
  const leafletRef = useRef<typeof Leaflet | null>(null);
  const [ready, setReady] = useState(false);
  const [states, setStates] = useState<LiveState[]>(["en_route", "risk", "critical", "no_signal"]);
  const [driverFilter, setDriverFilter] = useState("");
  const [vehicleFilter, setVehicleFilter] = useState("");
  const [tourFilter, setTourFilter] = useState("");
  const [autoCenter, setAutoCenter] = useState(true);
  const [showFilters, setShowFilters] = useState(false);
  const provider = getTileProvider("osm");

  const visibleTours = useMemo(
    () =>
      tours.filter(
        (t) =>
          (states.includes(t.state) || t.id === selectedTourId) &&
          (!driverFilter || t.driver?.id === driverFilter) &&
          (!vehicleFilter || t.vehicle?.id === vehicleFilter) &&
          (!tourFilter || t.id === tourFilter),
      ),
    [tours, states, driverFilter, vehicleFilter, tourFilter, selectedTourId],
  );

  useEffect(() => {
    let cancelled = false;
    void import("leaflet").then((L) => {
      if (cancelled || !containerRef.current || mapRef.current) return;
      leafletRef.current = L;
      const map = L.map(containerRef.current, { zoomControl: true, preferCanvas: false }).setView(
        [51.1, 10.0],
        6,
      );
      L.tileLayer(provider.tileUrl, {
        maxZoom: provider.maxZoom,
        attribution: provider.attribution,
      }).addTo(map);
      map.attributionControl.setPrefix(false);
      layerRef.current = L.layerGroup().addTo(map);
      mapRef.current = map;
      const observer = new ResizeObserver(() => map.invalidateSize());
      observer.observe(containerRef.current);
      setReady(true);
      (map as Leaflet.Map & { _observer?: ResizeObserver })._observer = observer;
    });
    return () => {
      cancelled = true;
      const map = mapRef.current as (Leaflet.Map & { _observer?: ResizeObserver }) | null;
      map?._observer?.disconnect();
      map?.remove();
      mapRef.current = null;
      layerRef.current = null;
    };
  }, [provider.tileUrl, provider.maxZoom, provider.attribution]);

  useEffect(() => {
    const L = leafletRef.current;
    const map = mapRef.current;
    const layer = layerRef.current;
    if (!ready || !L || !map || !layer) return;
    layer.clearLayers();
    const bounds = L.latLngBounds([]);

    const busyDepot = new Map<string, number>();
    for (const v of vehicles) {
      if (v.availability === "available" && !v.tour_id) {
        busyDepot.set(v.depot_id, (busyDepot.get(v.depot_id) ?? 0) + 1);
      }
    }
    for (const d of depots) {
      L.marker([d.lat, d.lng], { icon: depotIcon(L, busyDepot.get(d.id) ?? 0), zIndexOffset: 50 })
        .bindTooltip(`${escapeHtml(d.name)}<br/>${busyDepot.get(d.id) ?? 0} Fahrzeug(e) verfügbar`)
        .addTo(layer);
    }

    for (const d of devices) {
      const marker = L.marker([d.lat, d.lng], { icon: phoneIcon(L, d.fresh), zIndexOffset: 400 })
        .bindTooltip(
          `<strong>${escapeHtml(d.name)}</strong> · Handy-Standort<br/>` +
            `ohne laufende Tour${d.accuracy_m ? ` · ± ${Math.round(d.accuracy_m)} m` : ""}<br/>` +
            `Letzte Meldung: ${escapeHtml(ago(d.at, now))}`,
          { direction: "top", offset: [0, -12] },
        )
        .addTo(layer);
      if (onSelectDevice) marker.on("click", () => onSelectDevice(d.driverId));
      bounds.extend(marker.getLatLng());
    }

    const selected = visibleTours.find((t) => t.id === selectedTourId) ?? null;
    for (const tour of visibleTours) {
      const color = TONE_HEX[liveTone(tour.state)];
      const isSelected = tour.id === selectedTourId;
      const dim = selected && !isSelected;
      const planned = tour.planned_path.map((p) => [p.lat, p.lng] as [number, number]);
      L.polyline(planned, {
        color,
        weight: isSelected ? 3 : 2,
        opacity: dim ? 0.15 : isSelected ? 0.8 : 0.35,
        dashArray: "6 8",
      }).addTo(layer);
      if (tour.status !== "assigned" && tour.traveled_path.length > 1) {
        L.polyline(
          tour.traveled_path.map((p) => [p.lat, p.lng] as [number, number]),
          { color, weight: isSelected ? 5 : 3.5, opacity: dim ? 0.25 : 0.95 },
        ).addTo(layer);
      }
      // Neu berechnete Restroute ab GPS-Position (nur bei Abweichung von der Planstrecke)
      const fc = tour.forecast;
      if (
        fc?.source === "gps" &&
        fc.path.length > 1 &&
        tour.events.includes("route_deviation") &&
        !dim
      ) {
        L.polyline(
          fc.path.map((p) => [p.lat, p.lng] as [number, number]),
          { color: "#8b5cf6", weight: isSelected ? 3.5 : 2.5, opacity: 0.9, dashArray: "2 7" },
        )
          .bindTooltip(
            `Neu berechnete Restroute ab GPS-Position (${escapeHtml(tour.number)})<br/>` +
              `Tourende ${fmt.clock(tour.eta_end)} · ${escapeHtml(fmt.delta(fc.end_delay_minutes))} ggü. Plan` +
              `<br/>Mehrstrecke ca. ${escapeHtml(fmt.km(fc.extra_km))} (Luftlinie × Umwegfaktor)`,
            { sticky: true },
          )
          .addTo(layer);
        if (isSelected) for (const p of fc.path) bounds.extend([p.lat, p.lng]);
      }
      if (tour.status === "assigned") continue;
      const marker = L.marker([tour.position.lat, tour.position.lng], {
        icon: vehicleIcon(
          L,
          color,
          `${tour.vehicle?.plate ?? tour.number}`,
          isSelected,
          tour.state === "critical",
        ),
        title: `${tour.number} · ${tour.vehicle?.plate ?? ""}`,
        zIndexOffset: isSelected ? 1000 : tour.state === "critical" ? 500 : 200,
        opacity: dim ? 0.55 : 1,
      })
        .bindTooltip(
          `<strong>${escapeHtml(tour.vehicle?.plate ?? "")}</strong> · ${escapeHtml(tour.number)}<br/>` +
            `${escapeHtml(tour.driver?.name ?? "")}<br/>${escapeHtml(statusLabel("live", tour.state))}` +
            (tour.delay_minutes >= 1 ? ` · +${Math.round(tour.delay_minutes)} min` : "") +
            `<br/>Position: ${tour.position_source === "gps" ? "GPS (Fahrer-App)" : tour.execution_mode === "reported" ? "geschätzt (kein GPS)" : "simuliert"}` +
            `<br/>Letzte Meldung: ${escapeHtml(ago(tour.last_update, now))}`,
          { direction: "top", offset: [0, -14] },
        )
        .on("click", () => onSelectTour(tour.id))
        .addTo(layer);
      if (!dim) bounds.extend(marker.getLatLng());
    }
    if (selected) {
      selected.stops.forEach((s) => {
        L.marker([s.lat, s.lng], {
          icon: stopIcon(
            L,
            s.kind === "delivery" ? String(s.sequence) : "D",
            s.state,
            s.window_state,
          ),
          zIndexOffset: 300,
        })
          .bindTooltip(
            `${escapeHtml(s.customer ?? s.name)}<br/>${escapeHtml(s.city)} · Plan ${fmt.clock(
              s.planned_arrival,
            )}${s.arrival ? ` · ${s.state === "open" ? "ETA" : "Ist"} ${fmt.clock(s.arrival)} (${escapeHtml(fmt.delta(s.delay_minutes))})` : ""}`,
          )
          .addTo(layer);
      });
    }
    if (autoCenter) {
      if (selected) {
        const b = L.latLngBounds(
          selected.planned_path.map((p) => [p.lat, p.lng] as [number, number]),
        );
        b.extend([selected.position.lat, selected.position.lng]);
        for (const p of selected.forecast?.path ?? []) b.extend([p.lat, p.lng]);
        map.fitBounds(b, { padding: [48, 48], maxZoom: 11 });
      } else if (bounds.isValid()) {
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 9 });
      }
    }
  }, [
    ready,
    visibleTours,
    vehicles,
    depots,
    devices,
    selectedTourId,
    autoCenter,
    now,
    onSelectTour,
    onSelectDevice,
  ]);

  const drivers = useMemo(
    () =>
      tours
        .filter((t) => t.driver)
        .map((t) => t.driver!)
        .sort((a, b) => a.name.localeCompare(b.name, "de")),
    [tours],
  );

  const toggleState = (s: LiveState) =>
    setStates((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const t of tours) c[t.state] = (c[t.state] ?? 0) + 1;
    return c;
  }, [tours]);

  // Hinweis, warum für die ausgewählte Tour (noch) keine Fahrzeugposition erscheint
  const selectedTour = tours.find((t) => t.id === selectedTourId) ?? null;
  const positionHint = !selectedTour
    ? null
    : selectedTour.status === "assigned" || !selectedTour.started
      ? `${selectedTour.driver?.name ?? "Tour"}: Tour noch nicht gestartet – die Position erscheint, sobald der Fahrer die Tour in der Fahrer-App startet und die Standortübertragung einschaltet.`
      : selectedTour.execution_mode === "reported" &&
          selectedTour.position_source !== "gps" &&
          selectedTour.status === "in_progress"
        ? `${selectedTour.driver?.name ?? "Tour"}: keine GPS-Position empfangen – in der Fahrer-App ist die Standortübertragung aus. Angezeigt wird die letzte gemeldete Station.`
        : null;
  const gpsCount = tours.filter((t) => t.position_source === "gps").length;

  const selectCls =
    "h-8 rounded-lg border border-line bg-surface px-2 text-xs text-fg focus:border-accent focus:outline-none";

  return (
    <div className={`relative ${height} w-full overflow-hidden`}>
      <div
        ref={containerRef}
        className="osm-map h-full w-full"
        role="region"
        aria-label="Live-Karte der Fahrzeuge"
      />
      {/* Statusfilter */}
      <div className="pointer-events-none absolute top-3 right-3 left-14 z-[500] flex flex-wrap items-start justify-end gap-1.5">
        <div className="glass pointer-events-auto flex flex-wrap gap-1 rounded-xl border border-line p-1">
          {STATE_FILTERS.map((f) => {
            const active = states.includes(f.value);
            return (
              <button
                key={f.value}
                type="button"
                aria-pressed={active}
                onClick={() => toggleState(f.value)}
                className={`flex items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                  active ? "bg-surface-3 text-fg" : "text-fg-subtle hover:text-fg"
                }`}
              >
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ background: TONE_HEX[liveTone(f.value)], opacity: active ? 1 : 0.4 }}
                  aria-hidden
                />
                {f.label}
                <span className="text-fg-subtle tabular-nums">{counts[f.value] ?? 0}</span>
              </button>
            );
          })}
        </div>
        <div className="glass pointer-events-auto flex gap-1 rounded-xl border border-line p-1">
          <button
            type="button"
            onClick={() => setShowFilters((s) => !s)}
            aria-expanded={showFilters}
            title="Filter nach Fahrer, Fahrzeug und Tour"
            className={`rounded-lg p-1.5 ${showFilters || driverFilter || vehicleFilter || tourFilter ? "bg-surface-3 text-fg" : "text-fg-subtle hover:text-fg"}`}
          >
            <Filter className="h-3.5 w-3.5" aria-hidden />
          </button>
          <button
            type="button"
            onClick={() => setAutoCenter((a) => !a)}
            aria-pressed={autoCenter}
            title={autoCenter ? "Automatische Zentrierung aktiv" : "Automatische Zentrierung aus"}
            className={`rounded-lg p-1.5 ${autoCenter ? "bg-accent-soft text-accent-text" : "text-fg-subtle hover:text-fg"}`}
          >
            <Crosshair className="h-3.5 w-3.5" aria-hidden />
          </button>
        </div>
        {showFilters && (
          <div className="glass pointer-events-auto flex w-full flex-wrap justify-end gap-1.5 rounded-xl border border-line p-1.5 sm:w-auto">
            <select
              aria-label="Fahrer filtern"
              value={driverFilter}
              onChange={(e) => setDriverFilter(e.target.value)}
              className={selectCls}
            >
              <option value="">Alle Fahrer</option>
              {drivers.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Fahrzeug filtern"
              value={vehicleFilter}
              onChange={(e) => setVehicleFilter(e.target.value)}
              className={selectCls}
            >
              <option value="">Alle Fahrzeuge</option>
              {tours
                .filter((t) => t.vehicle)
                .map((t) => (
                  <option key={t.vehicle!.id} value={t.vehicle!.id}>
                    {t.vehicle!.plate}
                  </option>
                ))}
            </select>
            <select
              aria-label="Tour filtern"
              value={tourFilter}
              onChange={(e) => setTourFilter(e.target.value)}
              className={selectCls}
            >
              <option value="">Alle Touren</option>
              {tours.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.number}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
      {positionHint && (
        <p
          role="status"
          className="glass absolute bottom-9 left-1/2 z-[500] w-[min(92%,30rem)] -translate-x-1/2 rounded-xl border border-line px-3 py-2 text-center text-xs text-fg"
        >
          {positionHint}
        </p>
      )}
      <div className="pointer-events-none absolute bottom-2 left-2 z-[500] rounded-md bg-black/55 px-2 py-1 text-[10px] text-white/85">
        {gpsCount > 0
          ? `${gpsCount} ${gpsCount === 1 ? "Fahrzeug" : "Fahrzeuge"} mit GPS aus der Fahrer-App · übrige simuliert bzw. geschätzt`
          : "Simulierte Positionen"}{" "}
        · Strecken schematisch (Luftlinie)
      </div>
    </div>
  );
}
