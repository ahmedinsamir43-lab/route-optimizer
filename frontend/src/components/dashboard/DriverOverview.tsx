"use client";

import { AlertOctagon, Wifi, WifiOff } from "lucide-react";
import { useMemo, useState } from "react";

import { Pill } from "@/components/ui/Pill";
import { Progress } from "@/components/ui/Progress";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { ago, delayTone, fmt } from "@/lib/tms/format";
import { TONE_CLASSES, driverTone } from "@/lib/tms/status";
import type { DriverRow } from "@/lib/tms/types";

const ORDER: Record<string, number> = {
  driving: 0,
  loading: 1,
  break: 2,
  offline: 3,
  available: 4,
  unavailable: 5,
};

export function DriverOverview({
  drivers,
  now,
  onOpenTour,
}: {
  drivers: DriverRow[];
  now: string;
  onOpenTour: (tourId: string) => void;
}) {
  const [scope, setScope] = useState<"active" | "all">("active");
  const rows = useMemo(
    () =>
      drivers
        .filter(
          (d) =>
            scope === "all" ||
            (d.tour_phase && d.tour_phase !== "completed" && d.tour_phase !== "planned") ||
            d.status === "offline",
        )
        .sort(
          (a, b) =>
            (ORDER[a.status] ?? 9) - (ORDER[b.status] ?? 9) || a.name.localeCompare(b.name, "de"),
        ),
    [drivers, scope],
  );
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const d of drivers) c[d.status] = (c[d.status] ?? 0) + 1;
    return c;
  }, [drivers]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-4 py-2.5">
        {["driving", "loading", "break", "available", "unavailable", "offline"].map((s) => (
          <Pill key={s} tone={driverTone(s)}>
            {statusLabel("driver", s)} {counts[s] ?? 0}
          </Pill>
        ))}
        <div className="ml-auto">
          <Segmented
            size="xs"
            label="Fahrer anzeigen"
            value={scope}
            onChange={setScope}
            options={[
              { value: "active", label: "Im Einsatz" },
              { value: "all", label: "Alle" },
            ]}
          />
        </div>
      </div>
      {rows.length === 0 ? (
        <EmptyState title="Keine Fahrer im Einsatz" />
      ) : (
        <ul className="max-h-[420px] divide-y divide-line overflow-y-auto">
          {rows.map((d) => {
            const remaining = Math.min(
              d.remaining_drive_block_minutes,
              d.remaining_drive_day_minutes,
            );
            const running = d.tour_phase === "in_progress";
            const late = running ? (d.end_delay_minutes ?? d.delay_minutes ?? 0) : 0;
            const duty = running ? d.duty_forecast : null;
            return (
              <li key={d.id}>
                <button
                  type="button"
                  disabled={!d.tour_id}
                  onClick={() => d.tour_id && onOpenTour(d.tour_id)}
                  className="grid w-full grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_7rem] items-center gap-3 px-4 py-2.5 text-left text-xs transition enabled:hover:bg-surface-2 disabled:cursor-default"
                >
                  <span className="min-w-0">
                    <span className="flex items-center gap-2">
                      <span className="truncate text-[13px] font-medium text-fg">{d.name}</span>
                      {d.connection === "online" ? (
                        <Wifi className="h-3 w-3 shrink-0 text-good-text" aria-label="verbunden" />
                      ) : d.connection === "offline" ? (
                        <WifiOff
                          className="h-3 w-3 shrink-0 text-bad-text"
                          aria-label="keine Verbindung"
                        />
                      ) : null}
                    </span>
                    <span className="mt-0.5 flex items-center gap-1.5 text-fg-subtle">
                      <Pill tone={driverTone(d.status)}>{statusLabel("driver", d.status)}</Pill>
                      <span className="truncate">
                        {d.tour_number ?? d.absence_reason ?? "ohne Tour"}
                      </span>
                    </span>
                  </span>
                  <span className="min-w-0 text-fg-muted">
                    <span className="block truncate">{d.place ? `bei ${d.place}` : "–"}</span>
                    <span className="block text-fg-subtle">
                      {d.last_update ? ago(d.last_update, now) : "keine Position"}
                    </span>
                    {d.eta_end && d.tour_phase !== "completed" && (
                      <span className="block text-fg-subtle">
                        ETA {fmt.clock(d.eta_end)}
                        {running && Math.round(late) >= 5 && (
                          <span
                            className={`font-medium ${TONE_CLASSES[delayTone(late)].text}`}
                            title={`Verspätung am Tourende: Plan ${fmt.clock(d.planned_end ?? null)}, Prognose ${fmt.clock(d.eta_end)}`}
                          >
                            {" "}
                            <span className="whitespace-nowrap">· {fmt.delta(late)}</span> verspätet
                          </span>
                        )}
                      </span>
                    )}
                    {duty && duty.state !== "ok" && (
                      <span
                        className={`mt-0.5 flex items-start gap-1 font-medium ${
                          duty.state === "violation" ? "text-bad-text" : "text-warn-text"
                        }`}
                        title={`${duty.state === "violation" ? "Überschreitung" : "Knapp"}: ${duty.exceeded.join(", ")} – Prognose bis Tourende, Schätzung ohne Tachographendaten`}
                      >
                        <AlertOctagon className="mt-0.5 h-3 w-3 shrink-0" aria-hidden />
                        <span>
                          {duty.state === "violation"
                            ? "Arbeitszeit: Überschreitung droht"
                            : "Arbeitszeit: Grenze knapp"}
                        </span>
                      </span>
                    )}
                  </span>
                  <span
                    className="flex flex-col gap-1"
                    title="Verbleibende Lenkzeit bis zur nächsten Pflichtpause bzw. zum Tageslimit (Schätzung, keine Tachographendaten)"
                  >
                    <span
                      className={`text-right tabular-nums ${remaining < 45 && d.tour_phase === "in_progress" ? "text-warn-text" : "text-fg-muted"}`}
                    >
                      {fmt.minutes(remaining)}
                    </span>
                    <Progress
                      value={(d.progress ?? 0) * 100}
                      tone="accent"
                      label={`Tourfortschritt ${d.name}`}
                    />
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <p className="border-t border-line px-4 py-2 text-[11px] text-fg-subtle">
        Rest-Lenkzeit und Verspätung: Schätzung aus Planung, GPS und simuliertem Verlauf, kein
        Tachographennachweis.
      </p>
    </div>
  );
}
