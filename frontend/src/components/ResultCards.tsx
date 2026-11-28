"use client";

import {
  formatDuration,
  formatEuro,
  formatKm,
  formatLiters,
  formatPercent,
  savingTone,
} from "@/lib/format";
import type { OptimizeResponse } from "@/lib/types";

const TONE = {
  good: "text-good",
  bad: "text-bad",
  neutral: "text-fg-muted",
} as const;

function KpiCard({ label, value, before }: { label: string; value: string; before: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-2.5 py-1.5">
      <p
        className="truncate text-[11px] font-medium tracking-wide text-fg-subtle uppercase"
        title={label}
      >
        {label}
      </p>
      <p className="text-lg leading-snug font-semibold text-fg tabular-nums">{value}</p>
      <p className="text-[11px] text-fg-subtle tabular-nums">vorher: {before}</p>
    </div>
  );
}

function SavingCard({
  label,
  amount,
  text,
  detail,
  highlight = false,
}: {
  label: string;
  amount: number;
  text: string;
  detail?: string;
  highlight?: boolean;
}) {
  const tone = savingTone(amount);
  const prefix = tone === "bad" ? "Mehraufwand " : "";
  return (
    <div
      className={`rounded-lg border px-2.5 py-1.5 ${
        highlight ? "border-good-line bg-good-soft" : "border-line bg-surface"
      }`}
    >
      <p
        className="truncate text-[11px] font-medium tracking-wide text-fg-subtle uppercase"
        title={label}
      >
        {label}
      </p>
      <p className={`text-lg leading-snug font-semibold tabular-nums ${TONE[tone]}`}>
        {prefix}
        {text}
      </p>
      {detail && <p className="truncate text-[11px] text-fg-subtle tabular-nums">{detail}</p>}
    </div>
  );
}

export function ResultCards({ result }: { result: OptimizeResponse }) {
  const { original: o, optimized: p, savings: s } = result;
  const abs = Math.abs;
  return (
    <section aria-label="Ergebnis" className="flex flex-col gap-2">
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        <KpiCard
          label="Reine Fahrzeit"
          value={formatDuration(p.driving_minutes)}
          before={formatDuration(o.driving_minutes)}
        />
        <KpiCard
          label="Gesamteinsatzzeit"
          value={formatDuration(p.total_minutes)}
          before={formatDuration(o.total_minutes)}
        />
        <KpiCard
          label="Gesamtkilometer"
          value={formatKm(p.distance_km)}
          before={formatKm(o.distance_km)}
        />
        <KpiCard
          label="Gesamtkosten"
          value={formatEuro(p.total_cost_eur)}
          before={formatEuro(o.total_cost_eur)}
        />
      </div>
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        <SavingCard
          label="Zeitersparnis"
          amount={s.driving_minutes}
          text={formatDuration(abs(s.driving_minutes))}
          detail={`${formatPercent(s.driving_percent)} Fahrzeit · Einsatz: ${formatDuration(s.total_minutes)}`}
        />
        <SavingCard
          label="Benzinersparnis"
          amount={s.fuel_liters}
          text={formatLiters(abs(s.fuel_liters))}
          detail={`${formatKm(s.distance_km)} weniger (${formatPercent(s.distance_percent)})`}
        />
        <SavingCard
          label="Sprit-Ersparnis"
          amount={s.fuel_cost_eur}
          text={formatEuro(abs(s.fuel_cost_eur))}
          detail={`Personalkosten-Ersparnis: ${formatEuro(s.labor_cost_eur)}`}
        />
        <SavingCard
          label="Gesamtkosten-Ersparnis"
          amount={s.total_cost_eur}
          text={formatEuro(abs(s.total_cost_eur))}
          detail={formatPercent(s.total_cost_percent)}
          highlight={savingTone(s.total_cost_eur) === "good"}
        />
      </div>
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-fg-subtle">
        <span
          className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 font-medium ${
            result.traffic_aware ? "bg-good-soft text-good" : "bg-surface-2 text-fg-muted"
          }`}
        >
          <span
            aria-hidden
            className={`h-1.5 w-1.5 rounded-full ${result.traffic_aware ? "bg-good" : "bg-fg-subtle"}`}
          />
          {result.traffic_aware ? "Live-Verkehr (Abfahrt jetzt)" : "Ohne Verkehrslage"}
        </span>
        Vergleich auf Basis der Distanz- und Fahrzeitmatrix von Google zwischen eingegebener und
        optimierter Reihenfolge. Aufenthaltszeiten gesamt: {formatDuration(p.service_minutes)}.
      </p>
    </section>
  );
}
