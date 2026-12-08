"use client";

import { Smartphone } from "lucide-react";
import { useState } from "react";

import { PageHeader } from "@/components/shell/AppShell";
import { DeviceDetails } from "@/components/tms/DeviceStatus";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { useTms } from "@/lib/tms/data";
import { ago, fmt } from "@/lib/tms/format";
import { liveTone } from "@/lib/tms/status";
import { FleetMap } from "./FleetMap";
import { TourDrawer } from "./TourDrawer";
import { useSelectedTour } from "./TmsDashboard";

/** Modul Live-Karte: Vollbildkarte mit Tourenliste und Detailbereich. */
export function LiveMapView() {
  const { overview, error, refresh, updatedAt } = useTms();
  const [selected, select] = useSelectedTour();
  const [drawer, setDrawer] = useState(false);
  const open = (id: string | null) => {
    select(id);
    setDrawer(id !== null);
  };
  if (error && !overview) return <ErrorState message={error} onRetry={refresh} />;
  const active = overview?.tours.filter((t) => t.status !== "assigned") ?? [];
  const row = overview?.tours.find((t) => t.id === selected) ?? null;
  const deviceOf = (driverId: string | undefined) =>
    overview?.drivers.find((d) => d.id === driverId)?.device ?? null;
  return (
    <>
      <PageHeader
        title="Live-Karte"
        description={
          <span className="flex items-center gap-2">
            Alle Fahrzeuge und Touren des Betriebstags{" "}
            {overview?.meta.simulated && <SimulatedBadge />}
          </span>
        }
      />
      <div className="grid grid-cols-1 gap-4 px-4 pb-6 sm:px-6 lg:grid-cols-[minmax(0,1fr)_320px] [&>*]:min-w-0">
        <div className="overflow-hidden rounded-2xl border border-line shadow-card">
          {overview ? (
            <FleetMap
              tours={overview.tours}
              vehicles={overview.vehicles}
              depots={overview.depots}
              now={overview.meta.now}
              selectedTourId={selected}
              onSelectTour={open}
              height="h-[calc(100dvh-170px)] min-h-[480px]"
            />
          ) : (
            <Skeleton className="h-[70vh] rounded-none" />
          )}
        </div>
        <aside className="flex max-h-[calc(100dvh-170px)] min-h-0 flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-card">
          {row ? (
            <div className="border-b border-line p-4 text-xs">
              <div className="flex items-center gap-2">
                <p className="text-sm font-semibold text-fg">{row.vehicle?.plate}</p>
                <Pill tone={liveTone(row.state)}>{statusLabel("live", row.state)}</Pill>
                <button
                  type="button"
                  onClick={() => select(null)}
                  className="ml-auto text-fg-subtle hover:text-fg"
                >
                  schließen
                </button>
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-1.5 text-fg-muted">
                <dt className="text-fg-subtle">Tour</dt>
                <dd>{row.number}</dd>
                <dt className="text-fg-subtle">Fahrer</dt>
                <dd>{row.driver?.name}</dd>
                <dt className="text-fg-subtle">Letzte Meldung</dt>
                <dd>{overview ? ago(row.last_update, overview.meta.now) : "–"}</dd>
                <dt className="text-fg-subtle">Nächster Stopp</dt>
                <dd>
                  {row.next_stop ? `${row.next_stop.city} (${fmt.clock(row.next_stop.eta)})` : "–"}
                </dd>
                <dt className="text-fg-subtle">ETA Ziel</dt>
                <dd>{fmt.clock(row.eta_end)}</dd>
                <dt className="text-fg-subtle">Verspätung</dt>
                <dd>{Math.round(row.delay_minutes)} min</dd>
                <dt className="text-fg-subtle">Offene Stopps</dt>
                <dd>{row.stops_total - row.stops_done}</dd>
              </dl>
              <div className="mt-3 border-t border-line pt-3">
                <DeviceDetails device={deviceOf(row.driver?.id)} />
              </div>
              <button
                type="button"
                onClick={() => setDrawer(true)}
                className="mt-3 w-full rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent hover:bg-accent-hover"
              >
                Stopps, ETA und Nachrichten
              </button>
            </div>
          ) : null}
          <ul className="min-h-0 flex-1 divide-y divide-line overflow-y-auto">
            {active.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => open(t.id)}
                  className={`flex w-full items-center gap-3 px-4 py-2.5 text-left text-xs ${t.id === selected ? "bg-accent-soft" : "hover:bg-surface-2"}`}
                >
                  <span
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{
                      background: `var(--${liveTone(t.state) === "accent" ? "accent" : liveTone(t.state)})`,
                    }}
                    aria-hidden
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium text-fg">
                      {t.vehicle?.plate} · {t.number}
                    </span>
                    <span className="block truncate text-fg-subtle">
                      {t.driver?.name} · {t.next_stop ? `→ ${t.next_stop.city}` : "abgeschlossen"}
                    </span>
                  </span>
                  {deviceOf(t.driver?.id)?.state === "online" && (
                    <Smartphone
                      className="h-3.5 w-3.5 shrink-0 text-good-text"
                      aria-label="Fahrergerät verbunden"
                    />
                  )}
                  <span className="text-fg-subtle tabular-nums">
                    {Math.round(t.progress * 100)} %
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </aside>
      </div>
      {row && drawer && (
        <TourDrawer
          row={row}
          refreshKey={updatedAt}
          onClose={() => setDrawer(false)}
          onShowOnMap={() => setDrawer(false)}
        />
      )}
    </>
  );
}
