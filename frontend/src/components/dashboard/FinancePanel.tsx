"use client";

import { useEffect, useState } from "react";

import { Segmented } from "@/components/ui/Segmented";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { fetchFinance } from "@/lib/tms/api";
import { fmt } from "@/lib/tms/format";
import type { Finance, FinancePeriod } from "@/lib/tms/types";

const PERIODS: { value: FinancePeriod; label: string }[] = [
  { value: "today", label: "Heute" },
  { value: "yesterday", label: "Gestern" },
  { value: "week", label: "Woche" },
  { value: "month", label: "Monat" },
  { value: "custom", label: "Zeitraum" },
];

const PARTS: { key: keyof Finance["costs"]; label: string; color: string }[] = [
  { key: "labor", label: "Personal", color: "#3b82f6" },
  { key: "fuel", label: "Kraftstoff", color: "#8b5cf6" },
  { key: "vehicle", label: "Fahrzeug", color: "#06b6d4" },
  { key: "toll", label: "Maut", color: "#f59e0b" },
];

function Figure({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "good" | "bad";
}) {
  return (
    <div className="min-w-0">
      <p className="text-[11px] text-fg-subtle">{label}</p>
      <p
        className={`mt-0.5 text-base font-semibold tracking-tight tabular-nums ${
          tone === "good" ? "text-good-text" : tone === "bad" ? "text-bad-text" : "text-fg"
        }`}
      >
        {value}
      </p>
      {sub && <p className="text-[11px] text-fg-subtle">{sub}</p>}
    </div>
  );
}

function Bars({ series }: { series: Finance["series"] }) {
  if (series.length < 2) return null;
  const max = Math.max(1, ...series.map((s) => Math.max(s.cost, s.revenue)));
  const w = 100 / series.length;
  const dayFmt = new Intl.DateTimeFormat("de-DE", { day: "2-digit", month: "2-digit" });
  return (
    <figure>
      <svg
        viewBox="0 0 100 40"
        preserveAspectRatio="none"
        className="h-20 w-full"
        role="img"
        aria-label="Kosten und Umsatz je Tag"
      >
        {series.map((s, i) => (
          <g key={s.date}>
            <title>{`${dayFmt.format(new Date(s.date))}: Kosten ${fmt.eur(s.cost)}, Umsatz ${fmt.eur(s.revenue)}${s.forecast ? " (inkl. Prognose)" : ""}`}</title>
            <rect
              x={i * w + w * 0.12}
              y={40 - (s.revenue / max) * 38}
              width={w * 0.36}
              height={(s.revenue / max) * 38}
              fill="#22c55e"
              opacity={s.forecast ? 0.45 : 0.75}
              rx={0.4}
            />
            <rect
              x={i * w + w * 0.52}
              y={40 - (s.cost / max) * 38}
              width={w * 0.36}
              height={(s.cost / max) * 38}
              fill="#3b82f6"
              opacity={s.forecast ? 0.45 : 0.85}
              rx={0.4}
            />
          </g>
        ))}
      </svg>
      <figcaption className="mt-1 flex gap-3 text-[11px] text-fg-subtle">
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-[#22c55e]" />
          Umsatz
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-[#3b82f6]" />
          Kosten
        </span>
        <span className="ml-auto">
          {dayFmt.format(new Date(series[0]!.date))} –{" "}
          {dayFmt.format(new Date(series[series.length - 1]!.date))}
        </span>
      </figcaption>
    </figure>
  );
}

export function FinancePanel({ day, refreshKey }: { day: string; refreshKey: number | null }) {
  const [period, setPeriod] = useState<FinancePeriod>("today");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [data, setData] = useState<Finance | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const customReady = period !== "custom" || (from && to && from <= to);

  useEffect(() => {
    if (!customReady) return;
    let cancelled = false;
    fetchFinance(period, from, to)
      .then((f) => {
        if (!cancelled) {
          setData(f);
          setError(null);
        }
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [period, from, to, customReady, refreshKey, attempt]);

  const total = data?.costs.total ?? 0;
  const deviation =
    data && data.costs.planned_total ? (data.costs.total / data.costs.planned_total - 1) * 100 : 0;

  return (
    <div className="flex flex-col gap-4 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Zeitraum" value={period} onChange={setPeriod} options={PERIODS} />
        {period === "custom" && (
          <div className="flex items-center gap-1.5 text-xs text-fg-subtle">
            <input
              type="date"
              aria-label="Beginn"
              value={from}
              max={day}
              onChange={(e) => setFrom(e.target.value)}
              className="h-8 rounded-lg border border-line bg-surface-2 px-2 text-xs text-fg"
            />
            bis
            <input
              type="date"
              aria-label="Ende"
              value={to}
              max={day}
              onChange={(e) => setTo(e.target.value)}
              className="h-8 rounded-lg border border-line bg-surface-2 px-2 text-xs text-fg"
            />
          </div>
        )}
      </div>
      {period === "custom" && !customReady ? (
        <p className="text-xs text-fg-subtle">Bitte Beginn und Ende wählen (Beginn ≤ Ende).</p>
      ) : error ? (
        <ErrorState message={error} onRetry={() => setAttempt((a) => a + 1)} />
      ) : !data ? (
        <Skeleton className="h-48" />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3">
            <Figure
              label="Transportkosten"
              value={fmt.eur(total)}
              sub={`Plan ${fmt.eur(data.costs.planned_total)} (${deviation >= 0 ? "+" : "−"}${fmt.one(Math.abs(deviation))} %)`}
            />
            <Figure
              label="Umsatz"
              value={fmt.eur(data.revenue)}
              sub={`${fmt.int(data.orders)} Aufträge · ${fmt.int(data.tours)} Touren`}
            />
            <Figure
              label="Deckungsbeitrag"
              value={fmt.eur(data.contribution_margin)}
              sub={
                data.margin_percent !== null
                  ? `${fmt.one(data.margin_percent)} % vom Umsatz`
                  : undefined
              }
              tone={data.contribution_margin >= 0 ? "good" : "bad"}
            />
            <Figure
              label="Kosten je km"
              value={data.cost_per_km !== null ? `${fmt.two(data.cost_per_km)} €` : "–"}
              sub={fmt.km(data.km)}
            />
            <Figure
              label="Kosten je Auftrag"
              value={data.cost_per_order !== null ? fmt.eurExact(data.cost_per_order) : "–"}
            />
            <Figure
              label="Kraftstoff / CO₂"
              value={`${fmt.int(data.fuel_liters)} L`}
              sub={`≈ ${fmt.one(data.co2_kg / 1000)} t CO₂ (TTW)`}
            />
          </div>
          <div>
            <div
              className="flex h-2.5 overflow-hidden rounded-full bg-surface-3"
              role="img"
              aria-label="Kostenstruktur"
            >
              {PARTS.map((p) => (
                <div
                  key={p.key}
                  style={{
                    width: `${total ? (data.costs[p.key] / total) * 100 : 0}%`,
                    background: p.color,
                  }}
                />
              ))}
            </div>
            <ul className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
              {PARTS.map((p) => (
                <li key={p.key} className="flex items-center gap-1.5 text-fg-muted">
                  <span
                    className="h-2 w-2 shrink-0 rounded-sm"
                    style={{ background: p.color }}
                    aria-hidden
                  />
                  <span className="truncate">{p.label}</span>
                  <span className="ml-auto tabular-nums text-fg">{fmt.eur(data.costs[p.key])}</span>
                </li>
              ))}
            </ul>
          </div>
          <Bars series={data.series} />
          <p className="text-[11px] text-fg-subtle">
            {data.includes_forecast && "Enthält Prognosewerte für laufende und geplante Touren. "}
            {data.incomplete &&
              `Daten liegen erst ab ${new Date(data.data_available_from).toLocaleDateString("de-DE")} vor. `}
            Deckungsbeitrag = Umsatz − Transportkosten (ohne Gemeinkosten). Demodaten.
          </p>
        </>
      )}
    </div>
  );
}
