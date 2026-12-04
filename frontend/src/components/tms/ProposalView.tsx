"use client";

import { ArrowRight, Check, X } from "lucide-react";

import { Button } from "@/components/ui/Form";
import { Pill } from "@/components/ui/Pill";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";
import { useAction } from "@/lib/tms/hooks";
import { PROPOSAL_KIND, PROPOSAL_STATUS } from "@/lib/tms/labels";
import { useSession } from "@/lib/tms/session";
import type { Proposal } from "@/lib/tms/types";

type Outcome = {
  eta_end?: string | null;
  late_stops?: number;
  delay_minutes?: number | null;
  remaining_km?: number;
  cost_eur?: number;
  open_deliveries?: number;
};

function Compare({ before, after }: { before: Outcome; after: Outcome }) {
  const rows: [string, (o: Outcome) => string, (b: Outcome, a: Outcome) => number][] = [
    ["Ankunft Depot (ETA)", (o) => fmt.clock(o.eta_end ?? null), () => 0],
    [
      "Verspätung ggü. Plan",
      (o) => (o.delay_minutes == null ? "–" : `${Math.round(o.delay_minutes)} min`),
      (b, a) => (b.delay_minutes ?? 0) - (a.delay_minutes ?? 0),
    ],
    [
      "Zeitfensterverletzungen",
      (o) => String(o.late_stops ?? 0),
      (b, a) => (b.late_stops ?? 0) - (a.late_stops ?? 0),
    ],
    [
      "Restkilometer",
      (o) => fmt.km(o.remaining_km ?? 0),
      (b, a) => (b.remaining_km ?? 0) - (a.remaining_km ?? 0),
    ],
    [
      "Kosten (Prognose)",
      (o) => fmt.eurExact(o.cost_eur ?? 0),
      (b, a) => (b.cost_eur ?? 0) - (a.cost_eur ?? 0),
    ],
  ];
  return (
    <table className="w-full text-xs">
      <thead>
        <tr className="text-fg-subtle">
          <th className="py-1 text-left font-medium">Kennzahl</th>
          <th className="py-1 text-right font-medium">Vorher</th>
          <th className="py-1 text-right font-medium">Nachher</th>
        </tr>
      </thead>
      <tbody className="tabular-nums">
        {rows.map(([label, show, gain]) => {
          const g = gain(before, after);
          return (
            <tr key={label} className="border-t border-line/70">
              <td className="py-1 text-fg-muted">{label}</td>
              <td className="py-1 text-right text-fg-muted">{show(before)}</td>
              <td
                className={`py-1 text-right font-medium ${
                  g > 0.05 ? "text-good-text" : g < -0.05 ? "text-bad-text" : "text-fg"
                }`}
              >
                {show(after)}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** Darstellung eines Vorschlags mit Übernahme/Verwerfen durch den Disponenten. */
export function ProposalView({
  proposal,
  onDecided,
  compact = false,
}: {
  proposal: Proposal;
  onDecided?: (p: Proposal) => void;
  compact?: boolean;
}) {
  const { overview, refresh } = useTms();
  const { can } = useSession();
  const { busy, run } = useAction();
  const s = proposal.summary;
  const vehicle = (id: string | null) =>
    overview?.vehicles.find((v) => v.id === id)?.plate ?? id ?? "–";
  const driver = (id: string | null) =>
    overview?.drivers.find((d) => d.id === id)?.name ?? id ?? "–";
  const status = PROPOSAL_STATUS[proposal.status];

  const decide = async (action: "accept" | "reject") => {
    const res = await run(
      action,
      () => api<{ proposal: Proposal }>("POST", `proposals/${proposal.id}/${action}`),
      action === "accept" ? "Vorschlag übernommen" : "Vorschlag verworfen",
    );
    if (res) {
      refresh();
      onDecided?.(res.proposal);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Pill tone="violet" dot={false}>
          {PROPOSAL_KIND[proposal.kind]}
        </Pill>
        <Pill tone={status.tone}>{status.label}</Pill>
        <span className="text-xs text-fg-subtle">
          {fmt.dateTime(proposal.created_at)} · {proposal.created_by}
          {proposal.decided_by && ` · entschieden von ${proposal.decided_by}`}
        </span>
      </div>

      {proposal.kind === "reoptimize" && (
        <>
          <Compare before={s.before as Outcome} after={s.after as Outcome} />
          <p className="text-xs text-fg-subtle">
            {s.sequence_changed
              ? "Neue Reihenfolge der offenen Stopps. "
              : "Reihenfolge unverändert; Zeiten neu berechnet. "}
            {String(s.note ?? "")}
          </p>
        </>
      )}

      {proposal.kind === "replacement" && (
        <div className="grid grid-cols-2 gap-2 text-xs">
          <Info
            label="Ersatzfahrzeug"
            value={`${(s.vehicle as { plate: string }).plate} (${(s.vehicle as { type: string }).type})`}
          />
          <Info label="Fahrer" value={(s.driver as { name: string }).name} />
          <Info label="Abfahrt Depot" value={fmt.clock(String(s.start))} />
          <Info label="Ende (Plan)" value={fmt.clock(String(s.eta_end))} />
          <Info label="Strecke" value={fmt.km(Number(s.distance_km))} />
          <Info label="Kosten" value={fmt.eurExact(Number(s.cost_eur))} />
          <Info label="Übernommene Aufträge" value={(s.orders as string[]).join(", ") || "–"} />
          <Info label="Zeitfensterverletzungen" value={String(s.late_stops)} />
          {(s.warnings as string[]).length > 0 && (
            <ul className="col-span-2 list-disc pl-4 text-warn-text">
              {(s.warnings as string[]).map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
          <p className="col-span-2 text-fg-subtle">{String(s.note ?? "")}</p>
        </div>
      )}

      {proposal.kind === "auto_plan" && (
        <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          <Info label="Aufträge eingeplant" value={`${s.planned} / ${s.orders}`} />
          <Info label="Touren" value={String(s.tours)} />
          <Info label="Strecke" value={fmt.km(Number(s.distance_km))} />
          <Info label="Kosten" value={fmt.eur(Number(s.cost_eur))} />
          <Info label="Erlös" value={fmt.eur(Number(s.revenue_eur))} />
          <Info
            label="Deckungsbeitrag"
            value={fmt.eur(Number(s.revenue_eur) - Number(s.cost_eur))}
          />
          <Info label="Zeitfensterverletzungen" value={String(s.window_violations)} />
          <Info label="Ressourcen verfügbar" value={String(s.resources)} />
          <p className="col-span-full text-fg-subtle">Verfahren: {String(s.method)}</p>
        </div>
      )}

      {!compact && proposal.kind !== "reoptimize" && proposal.tours.length > 0 && (
        <ul className="flex flex-col gap-2">
          {proposal.tours
            .filter((t) => proposal.kind !== "replacement" || t.number.endsWith("-E"))
            .map((t) => (
              <li key={t.id} className="rounded-xl border border-line px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-semibold text-fg">{t.number}</span>
                  <span className="text-fg-muted">
                    {vehicle(t.vehicle_id)} · {driver(t.driver_id)}
                  </span>
                  <span className="text-fg-subtle tabular-nums">
                    {fmt.clock(t.planned_start)}–{fmt.clock(t.planned_end)} ·{" "}
                    {fmt.km(t.distance_km)} · {t.pallets} Pal. · {fmt.eur(t.cost)}
                  </span>
                  {t.window_violations > 0 && (
                    <Pill tone="warn" dot={false}>
                      {t.window_violations} Fensterverletzung(en)
                    </Pill>
                  )}
                </div>
                <p className="mt-1 flex flex-wrap items-center gap-1 text-fg-subtle">
                  {t.stops
                    .filter((x) => x.kind !== "depot_end")
                    .map((x, i) => (
                      <span key={`${t.id}-${i}`} className="inline-flex items-center gap-1">
                        {i > 0 && <ArrowRight className="h-3 w-3" aria-hidden />}
                        {x.kind === "transfer" ? `Umladen (${x.city})` : x.city}
                        {x.kind === "delivery" && ` ${fmt.clock(x.arrival)}`}
                      </span>
                    ))}
                </p>
              </li>
            ))}
        </ul>
      )}

      {proposal.unassigned.length > 0 && (
        <div className="rounded-xl border border-warn/40 bg-warn-soft px-3 py-2 text-xs">
          <p className="font-medium text-warn-text">
            Nicht eingeplant ({proposal.unassigned.length})
          </p>
          <ul className="mt-1 flex flex-col gap-0.5 text-fg-muted">
            {proposal.unassigned.map((u) => (
              <li key={u.order_id}>
                {u.number}: {u.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {proposal.status === "pending" && can("dispatch") && (
        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
          <Button
            variant="primary"
            icon={Check}
            busy={busy === "accept"}
            onClick={() => decide("accept")}
          >
            Übernehmen
          </Button>
          <Button icon={X} busy={busy === "reject"} onClick={() => decide("reject")}>
            Verwerfen
          </Button>
          <span className="text-[11px] text-fg-subtle">
            Der Vorschlag wird erst mit Ihrer Bestätigung wirksam (gültig 15 min, danach veraltet).
          </span>
        </div>
      )}
    </div>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-surface-2/60 px-2.5 py-1.5">
      <p className="text-[10px] text-fg-subtle">{label}</p>
      <p className="font-medium text-fg tabular-nums">{value}</p>
    </div>
  );
}
