"use client";

import { AdvancedMarker, ColorScheme, Map, Polyline, useMap } from "@vis.gl/react-google-maps";
import { useEffect } from "react";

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

/** Google-Karte mit optimierter Hauptroute (blau), Alternative (grün gestrichelt) und Stopps. */
export function RouteMap({
  result,
  roundTrip,
  mapId,
}: {
  result: OptimizeResponse | null;
  roundTrip: boolean;
  mapId: string;
}) {
  const theme = useTheme();
  const alt = result?.alternative_route;
  const markers = visibleMarkers(result, roundTrip);

  return (
    <div className="relative h-full min-h-[320px] w-full overflow-hidden rounded-xl border border-line lg:min-h-0">
      <Map
        // colorScheme gilt nur beim Erzeugen der Karte: bei Themenwechsel neu aufbauen
        key={theme}
        colorScheme={theme === "dark" ? ColorScheme.DARK : ColorScheme.LIGHT}
        mapId={mapId}
        defaultCenter={DEFAULT_CENTER}
        defaultZoom={6}
        gestureHandling="greedy"
        streetViewControl={false}
        className="absolute inset-0"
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
                className="flex h-7 w-7 items-center justify-center rounded-full border-2 border-white text-xs font-bold text-white shadow-md"
                style={{ background: markerColor(i, markers.length, roundTrip) }}
              >
                {s.position}
              </span>
            </AdvancedMarker>
          ) : null,
        )}
        <FitBounds result={result} />
      </Map>
      <MapLegend result={result} />
    </div>
  );
}
