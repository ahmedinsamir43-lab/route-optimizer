"use client";

import { Fragment } from "react";

import { formatClock, formatDuration, formatKm } from "@/lib/format";
import type { OptimizeResponse } from "@/lib/types";

/** Optimierte Reihenfolge mit Zeitplan: Ankunft, Zeitfenster, Wartezeit und Pausen. */
export function ScheduleList({ result }: { result: OptimizeResponse }) {
  const plan = result.optimized.timeplan;
  return (
    <ol className="flex flex-col gap-1.5 text-sm">
      {result.stops.map((s, i) => {
        const timing = plan?.stops[i];
        const leg = i > 0 ? result.optimized.legs[i - 1] : undefined;
        const breaks = plan?.breaks.filter((b) => b.after_position === i) ?? [];
        const hasWindow = Boolean(timing?.window_start || timing?.window_end);
        const late = (timing?.late_minutes ?? 0) > 0;
        return (
          <Fragment key={`${s.position}-${s.input_index}`}>
            {breaks.map((b) => (
              <li
                key={`pause-${b.start}`}
                className="ml-7 rounded-md bg-surface-2 px-2 py-1 text-xs text-fg-muted"
                title="Lenkzeitunterbrechung nach Art. 7 VO (EG) Nr. 561/2006"
              >
                Pause {Math.round(b.minutes)} min ab {formatClock(b.start)} (Lenk- und Ruhezeiten)
              </li>
            ))}
            <li className="flex gap-2">
              <span className="w-5 shrink-0 text-right font-semibold text-accent-text tabular-nums">
                {s.position}.
              </span>
              <span className="min-w-0 text-fg">
                {s.address}
                {s.service_time_minutes > 0 && (
                  <span className="text-fg-subtle"> · {s.service_time_minutes} min</span>
                )}
                {leg && (
                  <span className="block text-xs text-fg-subtle">
                    +{formatKm(leg.distance_km)}, {formatDuration(leg.driving_minutes)} Fahrt
                  </span>
                )}
                {timing && (
                  <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-fg-muted tabular-nums">
                    <span>
                      {i === 0 ? "ab" : "an"}{" "}
                      {formatClock(i === 0 ? timing.departure : timing.arrival)}
                    </span>
                    {timing.wait_minutes > 0 && (
                      <span>· {formatDuration(timing.wait_minutes)} Wartezeit</span>
                    )}
                    {hasWindow && (
                      <span
                        className={`rounded-full px-1.5 py-px font-medium ${
                          late ? "bg-bad-soft text-bad" : "bg-good-soft text-good"
                        }`}
                        title={
                          late
                            ? `Zeitfenster verletzt: ${formatDuration(timing.late_minutes)} zu spät`
                            : "Zeitfenster eingehalten"
                        }
                      >
                        {timing.window_start ?? "…"}–{timing.window_end ?? "…"}
                        {late ? ` · ${formatDuration(timing.late_minutes)} zu spät` : " ✓"}
                      </span>
                    )}
                  </span>
                )}
              </span>
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}
