import type { OptimizeResponse } from "@/lib/types";

export const PRIMARY_COLOR = "#2563eb"; // blau: optimierte Hauptroute
export const ALTERNATIVE_COLOR = "#16a34a"; // grün gestrichelt: spritsparend/alternativ
export const START_COLOR = "#059669";
export const END_COLOR = "#e11d48";
export const DEFAULT_CENTER = { lat: 51.1657, lng: 10.4515 }; // Mitte Deutschlands

/** Marker, die gezeichnet werden: Bei Rundtouren fällt das Ziel mit dem Start zusammen. */
export function visibleMarkers(result: OptimizeResponse | null, roundTrip: boolean) {
  const stops = result?.stops ?? [];
  return roundTrip ? stops.slice(0, -1) : stops;
}

export function markerColor(index: number, count: number, roundTrip: boolean): string {
  if (index === 0) return START_COLOR;
  if (!roundTrip && index === count - 1) return END_COLOR;
  return PRIMARY_COLOR;
}

export function MapLegend({ result, note }: { result: OptimizeResponse | null; note?: string }) {
  const alt = result?.alternative_route;
  if (!result && !note) return null;
  return (
    <div className="pointer-events-none absolute bottom-3 left-3 z-[500] max-w-[calc(100%-1.5rem)] rounded-lg bg-surface/95 px-3 py-2 text-xs text-fg-muted shadow">
      {result && (
        <p className="flex items-center gap-2">
          <span className="inline-block h-1 w-6 rounded" style={{ background: PRIMARY_COLOR }} />
          Optimierte Hauptroute
        </p>
      )}
      {alt && alt.differs_from_primary && (
        <p className="mt-1 flex items-center gap-2">
          <span
            className="inline-block h-0 w-6 border-t-2 border-dashed"
            style={{ borderColor: ALTERNATIVE_COLOR }}
          />
          {alt.label}
        </p>
      )}
      {note && <p className={result ? "mt-1 text-fg-subtle" : "text-fg-subtle"}>{note}</p>}
    </div>
  );
}
