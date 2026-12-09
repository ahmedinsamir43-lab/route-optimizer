"use client";

import {
  AlertOctagon,
  BellRing,
  ExternalLink,
  MapPin,
  MessageSquare,
  Phone,
  Route as RouteIcon,
  Satellite,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { TourForecast } from "@/components/dashboard/TourForecast";
import { CustomerNotice } from "@/components/tms/CustomerNotice";
import { MessageDialog } from "@/components/tms/Messages";
import { Drawer } from "@/components/ui/Overlay";
import { TourActions } from "@/components/tms/TourActions";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { Progress } from "@/components/ui/Progress";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { fetchTour } from "@/lib/tms/api";
import { delayTone, fmt } from "@/lib/tms/format";
import { storePrefill } from "@/lib/tms/prefill";
import { useSession } from "@/lib/tms/session";
import { TONE_CLASSES, liveTone, windowTone } from "@/lib/tms/status";
import type { CostBreakdown, TourDetail, TourRow, TourStopView } from "@/lib/tms/types";

/** Stopp mit Verspätung: Kunde sollte informiert werden. */
function needsNotice(s: TourStopView): boolean {
  return (
    s.kind === "delivery" &&
    (s.state === "open" || s.state === "current") &&
    (s.window_state === "late" || s.window_state === "risk" || s.delay_minutes >= 15)
  );
}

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
  const [allStops, setAllStops] = useState(false);
  const [chat, setChat] = useState(false);
  const [notice, setNotice] = useState<TourStopView | null>(null);
  const { can } = useSession();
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
        <LiveBox tour={t} onMessage={t.driver ? () => setChat(true) : undefined} />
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
            hint={
              t.forecast?.source === "gps"
                ? "ETA aus Restroute ab GPS-Position neu berechnet (inkl. Pausen)"
                : "ETA = Plan-Ankunft + aktuelle Verspätung (Fortschreibung)"
            }
          />
          <Stat
            label="Verspätung"
            value={
              <span className={TONE_CLASSES[delayTone(t.delay_minutes)].text}>
                {fmt.delta(t.delay_minutes)}
              </span>
            }
            hint="Abweichung des nächsten offenen Stopps von der Planankunft"
          />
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

        <TourForecast tour={t} />

        <section>
          <div className="mb-2 flex items-center gap-2">
            <h3 className="text-xs font-semibold tracking-wide text-fg-subtle uppercase">
              {allStops ? "Alle Stopps" : "Verbleibende Stopps"}
            </h3>
            <button
              type="button"
              onClick={() => setAllStops((v) => !v)}
              className="ml-auto text-xs text-accent-text hover:underline"
            >
              {allStops ? "nur verbleibende" : `alle ${t.stops.length} anzeigen`}
            </button>
          </div>
          {!allStops && t.stops.every((s) => s.state === "done") && (
            <p className="text-xs text-fg-subtle">Alle Stopps erledigt.</p>
          )}
          <ol className="relative flex flex-col gap-0 border-l border-line pl-4">
            {t.stops
              .filter((s) => allStops || !["done"].includes(s.state))
              .map((s) => (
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
                        {s.state === "open"
                          ? t.forecast?.source === "gps"
                            ? "ETA neu"
                            : "ETA"
                          : "Ist"}{" "}
                        {fmt.clock(s.arrival)}{" "}
                        <span
                          className={`font-medium ${TONE_CLASSES[delayTone(s.delay_minutes, s.window_state === "late")].text}`}
                        >
                          ({fmt.delta(s.delay_minutes)})
                        </span>
                      </>
                    )}
                    {s.window_start && s.window_end && (
                      <>
                        {" · "}Fenster {fmt.clock(s.window_start)}–{fmt.clock(s.window_end)}
                      </>
                    )}
                    {s.order_number && <> · {s.order_number}</>}
                  </p>
                  {needsNotice(s) && (
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                      <span className="text-fg-subtle">
                        {s.contact?.name ?? "Ansprechpartner nicht hinterlegt"}
                      </span>
                      {s.contact?.phone && (
                        <a
                          href={`tel:${s.contact.phone}`}
                          className="inline-flex items-center gap-1 text-accent-text hover:underline"
                        >
                          <Phone className="h-3.5 w-3.5" aria-hidden /> {s.contact.phone}
                        </a>
                      )}
                      {can("orders") && s.order_id && (
                        <button
                          type="button"
                          onClick={() => setNotice(s)}
                          className="inline-flex items-center gap-1 rounded-lg border border-line-strong px-2 py-0.5 font-medium text-fg hover:bg-surface-2"
                        >
                          <BellRing className="h-3.5 w-3.5" aria-hidden /> Verspätung avisieren
                        </button>
                      )}
                      {s.notified_at && (
                        <span className="text-good-text">
                          avisiert {fmt.dateTime(s.notified_at)}
                        </span>
                      )}
                    </div>
                  )}
                </li>
              ))}
          </ol>
          {d && d.breaks.length > 0 && (
            <p className="text-xs text-fg-subtle">
              {t.forecast?.source === "gps"
                ? "Lenkzeitunterbrechungen laut ursprünglichem Plan:"
                : "Geplante Lenkzeitunterbrechungen:"}{" "}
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
          </div>
          <TourActions tour={t} onChanged={() => setAttempt((a) => a + 1)} />
          <p className="text-[11px] text-fg-subtle">
            „Im Routenoptimierer öffnen“ übernimmt Stopps, Standzeiten und Zeitfenster. Die
            Berechnung dort nutzt echte Straßendaten (Google, Freikontingent) und startet erst nach
            Ihrem Klick auf „Route optimieren“.
          </p>
        </section>
      </div>
      <MessageDialog driver={chat && t.driver ? t.driver : null} onClose={() => setChat(false)} />
      {notice?.order_id && (
        <CustomerNotice
          orderId={notice.order_id}
          orderNumber={notice.order_number ?? notice.order_id}
          onClose={() => setNotice(null)}
          onSent={() => setAttempt((a) => a + 1)}
        />
      )}
    </Drawer>
  );
}

const EVENT_TEXT: Record<string, string> = {
  off_route: "weit abseits der geplanten Route",
  route_deviation: "Abweichung von der geplanten Route",
  gps_lost: "kein aktuelles GPS-Signal",
  breakdown: "Panne – Fahrzeug steht",
  unplanned_stop: "ungeplanter Halt",
  not_started: "Tour nicht gestartet",
  duty_overrun: "voraussichtliche Arbeitszeitüberschreitung",
  departure_unconfirmed: "Abfahrt nicht gemeldet (GPS außerhalb des Stopps)",
};

/** Live-Status: Position, Abweichung, nächster Stopp mit ETA, Kontakt. */
function LiveBox({ tour: t, onMessage }: { tour: TourRow; onMessage?: () => void }) {
  const next = t.next_stop;
  const nextStop = t.stops.find((s) => s.state === "open" || s.state === "current") ?? null;
  const remaining = t.stops.filter((s) => s.kind === "delivery" && s.state !== "done").length;
  const reasons = t.events.filter(
    (e) => e in EVENT_TEXT && !(e === "route_deviation" && t.events.includes("off_route")),
  );
  const source =
    t.position_source === "gps"
      ? "GPS der Fahrer-App"
      : t.position_source === "estimated"
        ? "geschätzt (kein GPS)"
        : "simuliert";
  return (
    <section
      className={`flex flex-col gap-2 rounded-xl border p-3 ${
        t.state === "critical" ? "border-bad/50 bg-bad-soft" : "border-line bg-surface-2/40"
      }`}
    >
      {reasons.length > 0 && (
        <p className="flex items-center gap-1.5 text-sm font-semibold text-bad-text">
          <AlertOctagon className="h-4 w-4" aria-hidden />
          {reasons
            .map((e) =>
              (e === "off_route" || e === "route_deviation") && t.off_route_km
                ? `${EVENT_TEXT[e]} (${Math.round(t.off_route_km)} km)`
                : EVENT_TEXT[e],
            )
            .join(" · ")}
          {t.resume_at ? ` · Weiterfahrt ca. ${fmt.clock(t.resume_at)}` : ""}
        </p>
      )}
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-fg-subtle">Nächster Stopp</dt>
          <dd className="font-medium text-fg">{next ? next.city : "–"}</dd>
        </div>
        <div>
          <dt className="text-fg-subtle">ETA nächster Stopp</dt>
          <dd className="font-medium text-fg tabular-nums">
            {fmt.clock(next?.eta ?? null)}
            {nextStop && nextStop.arrival && (
              <span
                className={`ml-1 text-[11px] ${TONE_CLASSES[delayTone(nextStop.delay_minutes, nextStop.window_state === "late")].text}`}
              >
                ({fmt.delta(nextStop.delay_minutes)}, Plan {fmt.clock(nextStop.planned_arrival)})
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-fg-subtle">ETA Tourende</dt>
          <dd className="font-medium text-fg tabular-nums">
            {t.status === "aborted" ? "offen" : fmt.clock(t.eta_end)}
            {t.forecast && (
              <span
                className={`ml-1 text-[11px] ${TONE_CLASSES[delayTone(t.forecast.end_delay_minutes)].text}`}
              >
                ({fmt.delta(t.forecast.end_delay_minutes)})
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-fg-subtle">Offene Zustellungen</dt>
          <dd className="font-medium text-fg tabular-nums">{remaining}</dd>
        </div>
      </dl>
      <p className="flex items-center gap-1.5 text-[11px] text-fg-subtle">
        <Satellite className="h-3.5 w-3.5" aria-hidden /> Position: {source} · letzte Meldung{" "}
        {fmt.clock(t.last_update)}
        {t.off_route_km !== null && t.off_route_km !== undefined && !reasons.length
          ? ` · ${fmt.one(t.off_route_km)} km neben der Planstrecke`
          : ""}
      </p>
      {onMessage && (
        <button
          type="button"
          onClick={onMessage}
          className="inline-flex items-center gap-1.5 self-start rounded-lg border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-fg hover:bg-surface-2"
        >
          <MessageSquare className="h-3.5 w-3.5" aria-hidden /> Nachricht an {t.driver?.name}
        </button>
      )}
    </section>
  );
}
