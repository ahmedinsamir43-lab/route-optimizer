"use client";

import { AdvancedMarker, Map, Polyline, useMap } from "@vis.gl/react-google-maps";
import { useEffect } from "react";

import type { OptimizeResponse } from "@/lib/types";

const PRIMARY_COLOR = "#2563eb"; // blau
const ALTERNATIVE_COLOR = "#16a34a"; // grün

const DEFAULT_CENTER = { lat: 51.1657, lng: 10.4515 }; // Mitte Deutschlands
const MAP_ID = process.env.NEXT_PUBLIC_GOOGLE_MAP_ID || "DEMO_MAP_ID";

/** Gestrichelte Linie: unsichtbarer Strich plus wiederholtes Liniensymbol. */
const DASHED_ICONS: google.maps.IconSequence[] = [
  {
    icon: { path: "M 0,-1 0,1", strokeOpacity: 1, strokeWeight: 3, scale: 3 },
    offset: "0",
    repeat: "14px",
  },
];

function FitBounds({ result }: { result: OptimizeResponse | null }) {
  const map = useMap();
  useEffect(() => {
    if (!map || !result) return;
    const bounds = new google.maps.LatLngBounds();
    let count = 0;
    for (const p of result.primary_route?.path ?? []) {
      bounds.extend(p);
      count++;
    }
    for (const s of result.stops) {
      if (s.location) {
        bounds.extend(s.location);
        count++;
      }
    }
    if (count > 0) map.fitBounds(bounds, 48);
  }, [map, result]);
  return null;
}

export function RouteMap({
  result,
  roundTrip,
}: {
  result: OptimizeResponse | null;
  roundTrip: boolean;
}) {
  const alt = result?.alternative_route;
  const stops = result?.stops ?? [];
  // Bei Rundtouren fällt das Ziel mit dem Start zusammen: nur einen Marker zeichnen.
  const markers = roundTrip ? stops.slice(0, -1) : stops;

  return (
    <div className="relative h-full min-h-[420px] w-full overflow-hidden rounded-xl border border-slate-200">
      <Map
        mapId={MAP_ID}
        defaultCenter={DEFAULT_CENTER}
        defaultZoom={6}
        gestureHandling="greedy"
        disableDefaultUI={false}
        streetViewControl={false}
        className="h-full w-full"
      >
        {alt && alt.differs_from_primary && (
          <Polyline
            path={alt.path}
            strokeColor={ALTERNATIVE_COLOR}
            strokeOpacity={0}
            icons={DASHED_ICONS}
            zIndex={1}
          />
        )}
        {result?.primary_route && (
          <Polyline
            path={result.primary_route.path}
            strokeColor={PRIMARY_COLOR}
            strokeOpacity={0.9}
            strokeWeight={5}
            zIndex={2}
          />
        )}
        {markers.map((s, i) =>
          s.location ? (
            <AdvancedMarker
              key={`${s.position}-${s.input_index}`}
              position={s.location}
              title={`${s.position}. ${s.address}`}
              zIndex={10 + i}
            >
              <span
                className={`flex h-7 w-7 items-center justify-center rounded-full border-2 border-white text-xs font-bold text-white shadow-md ${
                  i === 0
                    ? "bg-emerald-600"
                    : !roundTrip && i === markers.length - 1
                      ? "bg-rose-600"
                      : "bg-blue-600"
                }`}
              >
                {s.position}
              </span>
            </AdvancedMarker>
          ) : null,
        )}
        <FitBounds result={result} />
      </Map>
      {result && (
        <div className="absolute bottom-3 left-3 rounded-lg bg-white/95 px-3 py-2 text-xs text-slate-700 shadow">
          <p className="flex items-center gap-2">
            <span className="inline-block h-1 w-6 rounded" style={{ background: PRIMARY_COLOR }} />
            Optimierte Hauptroute
          </p>
          {alt && alt.differs_from_primary && (
            <p className="mt-1 flex items-center gap-2">
              <span
                className="inline-block h-0 w-6 border-t-2 border-dashed"
                style={{ borderColor: ALTERNATIVE_COLOR }}
              />
              {alt.label}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
