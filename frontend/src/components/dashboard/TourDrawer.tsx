"use client";

import { ExternalLink, MapPin, Route as RouteIcon, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Drawer } from "@/components/ui/Overlay";
import { PhaseBadge, Pill, SimulatedBadge } from "@/components/ui/Pill";
import { Progress } from "@/components/ui/Progress";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { fetchTour } from "@/lib/tms/api";
import { fmt } from "@/lib/tms/format";
import { storePrefill } from "@/lib/tms/prefill";
import { liveTone, windowTone } from "@/lib/tms/status";
import type { CostBreakdown, TourDetail, TourRow } from "@/lib/tms/types";

function Stat({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return (
    <div className="rounded-xl border border-line bg-surface-2/60 px-3 py-2" title={hint}>
      <p className="text-[11px] text-fg-subtle">{label}</p>
      <p className="mt-0.5 text-sm font-semibold text-fg tabular-nums">{value}</p>
    </div>
  );
}

const COST_ROWS: [keyof CostBreakdown, string][] = [
  ["fuel_eur", "Kraftstoff"],
  ["labor_eur", "Personal"],
  ["toll_eur", "Maut"],
  ["vehicle_eur", "Fahrzeug"],
  ["total_eur", "Gesamt"],
];

export function TourDrawer({
  row,
  refreshKey,
  onClose,
  onShowOnMap,
}: {
  row: TourRow | null;
  refreshKey: number | null;
  onClose: () => void;
  onShowOnMap: () => void;
}) {
  const router = useRouter();
  const [detail, setDetail] = useState<TourDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const id = row?.id ?? null;

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    fetchTour(id)
      .then((d) => {
        if (!cancelled) {
          setDetail(d);
          setError(null);
        }
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [id, refreshKey, attempt]);

  if (!row) return null;
  const d = detail && detail.id === row.id ? detail : null;
  const t = d ?? row;
  const savingKm = t.reference_distance_km - t.distance_km;
  const savingEur = t.reference_cost - t.planned_cost;

  const openInOptimizer = () => {
    storePrefill(row);
    router.push(`/tourenplanung?tour=${encodeURIComponent(row.id)}`);
  };

  return (
    <Drawer
      open
      onClose={onClose}
      title={
        <span className="flex flex-wrap items-center gap-2">
          {t.number}
          <Pill tone={liveTone(t.state)}>{statusLabel("live", t.state)}</Pill>
          {t.simulated && <SimulatedBadge />}
        </span>
      }
      subtitle={`${t.depot.name} · ${t.vehicle?.plate ?? "–"} (${t.vehicle?.type ?? "–"}) · ${t.driver?.name ?? "–"}`}
    >
      <div className="flex flex-col gap-5 p-5">
        <div>
          <div className="mb-1.5 flex justify-between text-xs text-fg-subtle">
            <span>
              Fortschritt {Math.round(t.progress * 100)} % · {t.stops_done} von {t.stops_total}{" "}
              Zustellungen
            </span>
            <span>Letzte Meldung {fmt.clock(t.last_update)}</span>
          </div>
          <Progress
            value={t.progress * 100}
            tone={liveTone(t.state) === "idle" ? "accent" : liveTone(t.state)}
            label="Tourfortschritt"
          />
        </div>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat label="Abfahrt (Plan)" value={fmt.clock(t.planned_start)} />
          <Stat label="Ankunft (Plan)" value={fmt.clock(t.planned_end)} />
          <Stat
            label="ETA"
            value={t.status === "aborted" ? "offen" : fmt.clock(t.eta_end)}
            hint="ETA = Plan-Ankunft + aktuelle Verspätung (Fortschreibung)"
          />
          <Stat label="Verspätung" value={`${Math.round(t.delay_minutes)} min`} />
          <Stat label="Strecke (Plan)" value={fmt.km(t.distance_km)} />
          <Stat label="Gefahren" value={fmt.km(t.driven_km)} />
          <Stat
            label="Lenkzeit bis Pause"
            value={fmt.minutes(t.remaining_drive_block_minutes)}
            hint="Schätzung aus Plan und Verlauf (Art. 7 VO (EG) 561/2006) – keine Tachographendaten"
          />
          <Stat
            label="Tageslenkzeit Rest"
            value={fmt.minutes(t.remaining_drive_day_minutes)}
            hint="Schätzung (9 h, Art. 6 VO (EG) 561/2006) – keine Tachographendaten"
          />
        </div>
        <p className="-mt-3 text-[11px] text-fg-subtle">
          Lenkzeiten sind geschätzt (Planung und simulierter Verlauf). GPS-Daten ersetzen keine
          Tachographendaten und sind kein rechtsverbindlicher Nachweis.
        </p>

        <section>
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
            Stopps
          </h3>
          <ol className="relative flex flex-col gap-0 border-l border-line pl-4">
            {t.stops.map((s) => (
              <li key={s.sequence} className="relative pb-3">
                <span
                  className={`absolute top-1 -left-[21px] h-2.5 w-2.5 rounded-full border-2 ${
                    s.state === "done"
                      ? "border-good bg-good"
                      : s.state === "current"
                        ? "border-accent bg-accent"
                        : s.state === "blocked"
                          ? "border-bad bg-surface"
                          : "border-line-strong bg-surface"
                  }`}
                  aria-hidden
                />
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="text-[13px] font-medium text-fg">
                    {s.kind === "delivery" ? `${s.sequence}. ${s.customer ?? s.name}` : s.name}
                  </span>
                  <span className="text-xs text-fg-subtle">{s.city}</span>
                  {s.kind === "delivery" && s.window_state && (
                    <Pill tone={windowTone(s.window_state)} dot={false} className="ml-auto">
                      {statusLabel("window", s.window_state)}
                    </Pill>
                  )}
                </div>
                <p className="mt-0.5 text-xs text-fg-muted tabular-nums">
                  Plan {fmt.clock(s.planned_arrival)}
                  {s.arrival && (
                    <>
                      {" · "}
                      {s.state === "open" ? "ETA" : "Ist"} {fmt.clock(s.arrival)}
                    </>
                  )}
                  {s.window_start && s.window_end && (
                    <>
                      {" · "}Fenster {fmt.clock(s.window_start)}–{fmt.clock(s.window_end)}
                    </>
                  )}
                  {s.order_number && <> · {s.order_number}</>}
                </p>
              </li>
            ))}
          </ol>
          {d && d.breaks.length > 0 && (
            <p className="text-xs text-fg-subtle">
              Geplante Lenkzeitunterbrechungen:{" "}
              {d.breaks
                .map((b) => `${fmt.clock(b.start)} (${Math.round(b.minutes)} min)`)
                .join(", ")}
            </p>
          )}
        </section>

        <section>
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
            Kosten
          </h3>
          {d ? (
            <table className="w-full text-xs">
              <thead>
                <tr className="text-fg-subtle">
                  <th className="py-1 text-left font-medium">Kostenart</th>
                  <th className="py-1 text-right font-medium">Referenz</th>
                  <th className="py-1 text-right font-medium">Plan</th>
                  <th className="py-1 text-right font-medium">Ist/Prognose</th>
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {COST_ROWS.map(([key, label]) => (
                  <tr
                    key={key}
                    className={
                      key === "total_eur"
                        ? "border-t border-line font-semibold text-fg"
                        : "text-fg-muted"
                    }
                  >
                    <td className="py-1">{label}</td>
                    <td className="py-1 text-right">
                      {fmt.eurExact(d.reference_cost_breakdown[key])}
                    </td>
                    <td className="py-1 text-right">
                      {fmt.eurExact(d.planned_cost_breakdown[key])}
                    </td>
                    <td className="py-1 text-right">{fmt.eurExact(d.cost_breakdown[key])}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : error ? (
            <ErrorState message={error} onRetry={() => setAttempt((a) => a + 1)} />
          ) : (
            <Skeleton className="h-28" />
          )}
          <div className="mt-3 flex flex-wrap gap-2 text-xs">
            {savingKm >= 0.5 ? (
              <Pill tone="good" dot={false}>
                Optimierung: −{fmt.km(savingKm)} · −{fmt.eur(savingEur)} ggü. Referenz
              </Pill>
            ) : (
              <Pill tone="idle" dot={false}>
                Reihenfolge bereits optimal (keine Einsparung ggü. Referenz)
              </Pill>
            )}
            <Pill tone="idle" dot={false}>
              Umsatz {fmt.eur(t.revenue)} · DB {fmt.eur(t.revenue - t.estimated_cost)}
            </Pill>
            <Pill tone="idle" dot={false}>
              Auslastung {fmt.pct(t.utilization)}
            </Pill>
          </div>
          {d && (
            <p className="mt-2 text-[11px] text-fg-subtle">
              Planung: {d.optimizer}, Ziel{" "}
              {d.optimization_mode === "TOTAL_COST" ? "Gesamtkosten" : d.optimization_mode}.
              Referenz = Auftragseingangsreihenfolge. Ladung {fmt.int(d.load.weight_kg)} kg,{" "}
              {d.load.pallets} Paletten.
            </p>
          )}
        </section>

        {d && d.history.length > 0 && (
          <section>
            <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
              Historie
            </h3>
            <ul className="flex flex-col gap-1 text-xs text-fg-muted">
              {d.history.map((h) => (
                <li key={`${h.at}-${h.status}`} className="flex gap-3 tabular-nums">
                  <span className="w-36 shrink-0 text-fg-subtle tabular-nums">
                    {fmt.dateTime(h.at)}
                  </span>
                  <span>{statusLabel("tour", h.status)}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="flex flex-col gap-2 border-t border-line pt-4">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={onShowOnMap}
              className="inline-flex items-center gap-1.5 rounded-lg border border-line-strong px-3 py-1.5 text-xs font-medium text-fg hover:bg-surface-2"
            >
              <MapPin className="h-3.5 w-3.5" aria-hidden /> Auf Karte zeigen
            </button>
            <button
              type="button"
              onClick={openInOptimizer}
              className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent hover:bg-accent-hover"
            >
              <RouteIcon className="h-3.5 w-3.5" aria-hidden /> Im Routenoptimierer öffnen
              <ExternalLink className="h-3 w-3 opacity-80" aria-hidden />
            </button>
            <span
              className="inline-flex cursor-not-allowed items-center gap-1.5 rounded-lg border border-dashed border-line-strong px-3 py-1.5 text-xs text-fg-subtle"
              title="Dynamische Neuoptimierung ab aktueller Fahrzeugposition mit Vorher-Nachher-Vergleich"
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden /> Live-Neuoptimierung{" "}
              <PhaseBadge phase={4} />
            </span>
          </div>
          <p className="text-[11px] text-fg-subtle">
            „Im Routenoptimierer öffnen“ übernimmt Stopps, Standzeiten und Zeitfenster. Die
            Berechnung dort nutzt echte Straßendaten (Google, Freikontingent) und startet erst nach
            Ihrem Klick auf „Route optimieren“.
          </p>
        </section>
      </div>
    </Drawer>
  );
}
