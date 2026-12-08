"use client";

import { AlertOctagon, AlertTriangle, Navigation } from "lucide-react";

import { Progress } from "@/components/ui/Progress";
import { delayTone, fmt } from "@/lib/tms/format";
import { TONE_CLASSES, type Tone } from "@/lib/tms/status";
import type { CostBreakdown, ForecastCheck, ForecastState, TourRow } from "@/lib/tms/types";

const STATE_TONE: Record<ForecastState, Tone> = { ok: "good", warning: "warn", violation: "bad" };
const STATE_TEXT: Record<ForecastState, string> = {
  ok: "eingehalten",
  warning: "knapp",
  violation: "überschritten",
};

const EXTRA_ROWS: [keyof CostBreakdown, string][] = [
  ["fuel_eur", "Kraftstoff"],
  ["labor_eur", "Personal"],
  ["toll_eur", "Maut"],
  ["vehicle_eur", "Fahrzeug"],
];

function Tile({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  tone?: Tone;
}) {
  return (
    <div className="rounded-xl border border-line bg-surface-2/60 px-3 py-2">
      <p className="text-[11px] text-fg-subtle">{label}</p>
      <p className="mt-0.5 text-sm font-semibold text-fg tabular-nums">{value}</p>
      {sub && (
        <p
          className={`text-[11px] tabular-nums ${tone ? TONE_CLASSES[tone].text : "text-fg-subtle"}`}
        >
          {sub}
        </p>
      )}
    </div>
  );
}

function hours(m: number): string {
  const h = m / 60;
  return Number.isInteger(h) ? `${h} h` : `${fmt.one(h)} h`;
}

function CheckRow({ c }: { c: ForecastCheck }) {
  const tone = STATE_TONE[c.state];
  return (
    <li className="flex flex-col gap-1" title={c.basis}>
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="text-fg">{c.label}</span>
        <span className={`tabular-nums ${TONE_CLASSES[tone].text}`}>
          {fmt.minutes(c.minutes)} von max. {hours(c.limit)} · {STATE_TEXT[c.state]}
        </span>
      </div>
      <Progress
        value={Math.min(100, (c.minutes / c.limit) * 100)}
        tone={tone}
        label={`${c.label}: ${fmt.minutes(c.minutes)} von ${hours(c.limit)}`}
      />
    </li>
  );
}

/**
 * Prognose einer laufenden Tour: Restplan ab GPS-Position (bzw. Fortschreibung),
 * Abweichung des Tourendes, Mehrstrecke, Mehrarbeitszeit, Mehrkosten und Tagesgrenzen.
 */
export function TourForecast({ tour: t }: { tour: TourRow }) {
  const f = t.forecast;
  if (!f) return null;
  const exceeded = f.checks.filter((c) => c.state !== "ok");
  const quiet =
    f.source === "plan" &&
    f.state === "ok" &&
    Math.abs(f.end_delay_minutes) < 10 &&
    f.extra_km < 1 &&
    (f.extra_cost?.total_eur ?? 0) < 5;

  if (quiet) {
    return (
      <p className="rounded-xl border border-line bg-surface-2/40 px-3 py-2 text-xs text-fg-muted">
        Prognose: Tourende {fmt.clock(t.eta_end)} ({fmt.delta(f.end_delay_minutes)} ggü. Plan),
        Lenk- und Arbeitszeit innerhalb der Tagesgrenzen, Mehrkosten{" "}
        {fmt.eurExact(f.extra_cost?.total_eur ?? 0)}.
      </p>
    );
  }

  return (
    <section className="flex flex-col gap-3">
      <div>
        <h3 className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
          <Navigation className="h-3.5 w-3.5" aria-hidden />
          {f.source === "gps" ? "Neuberechnung ab GPS-Position" : "Prognose (Fortschreibung)"}
        </h3>
        <p className="mt-0.5 text-[11px] text-fg-subtle">
          {f.source === "gps"
            ? `Restroute von der GPS-Meldung ${fmt.clock(t.last_update)} über alle offenen Stopps neu berechnet (Reihenfolge unverändert).`
            : "Fortschreibung des Plans mit dem aktuellen Verlauf."}
        </p>
      </div>

      {exceeded.length > 0 && (
        <div
          role="alert"
          className={`flex flex-col gap-1 rounded-xl border px-3 py-2 text-xs ${
            f.state === "violation"
              ? "border-bad/50 bg-bad-soft text-bad-text"
              : "border-warn/50 bg-warn-soft text-warn-text"
          }`}
        >
          <p className="flex items-center gap-1.5 text-sm font-semibold">
            {f.state === "violation" ? (
              <AlertOctagon className="h-4 w-4" aria-hidden />
            ) : (
              <AlertTriangle className="h-4 w-4" aria-hidden />
            )}
            {f.state === "violation"
              ? "Voraussichtliche Arbeitszeitüberschreitung"
              : "Tagesgrenze wird knapp"}
          </p>
          <ul className="flex flex-col gap-0.5">
            {exceeded.map((c) => (
              <li key={c.key}>
                {c.label}: {fmt.minutes(c.minutes)} (
                {c.state === "violation"
                  ? `Grenze ${hours(c.limit)}`
                  : `Hinweis ab ${hours(c.warn)}`}
                ) – {c.basis}
              </li>
            ))}
          </ul>
          <p className="text-[11px] opacity-90">
            Empfehlung: Fahrer kontaktieren, Pausen und Restfahrt abstimmen, ggf. Stopps abgeben
            („Tour neu optimieren“ als Vorschlag).
          </p>
        </div>
      )}

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Tile
          label="Tourende Plan → Prognose"
          value={`${fmt.clock(t.planned_end)} → ${fmt.clock(t.eta_end)}`}
          sub={`${fmt.delta(f.end_delay_minutes)} Abweichung`}
          tone={delayTone(f.end_delay_minutes)}
        />
        <Tile
          label="Mehrstrecke"
          value={`+${fmt.km(f.extra_km)}`}
          sub={f.source === "gps" ? "Umweg über aktuelle Position" : "aus Verlauf"}
        />
        <Tile
          label="Mehrarbeitszeit"
          value={fmt.delta(f.extra_work_minutes)}
          sub={`Arbeitszeit ${fmt.minutes(f.work_minutes)}`}
          tone={f.extra_work_minutes >= 30 ? "warn" : undefined}
        />
        <Tile
          label="Mehrkosten"
          value={fmt.eurDelta(f.extra_cost?.total_eur ?? 0)}
          sub={`Kraftstoff ${fmt.eurDelta(f.extra_cost?.fuel_eur ?? 0)} · Personal ${fmt.eurDelta(f.extra_cost?.labor_eur ?? 0)}`}
          tone={(f.extra_cost?.total_eur ?? 0) >= 50 ? "warn" : undefined}
        />
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <p className="mb-1.5 text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">
            Tagesgrenzen (Prognose bis Tourende)
          </p>
          <ul className="flex flex-col gap-2">
            {f.checks.map((c) => (
              <CheckRow key={c.key} c={c} />
            ))}
          </ul>
        </div>
        <div>
          <p className="mb-1.5 text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">
            Mehrkosten ggü. Plan
          </p>
          <table className="w-full text-xs">
            <tbody className="tabular-nums">
              {EXTRA_ROWS.map(([key, label]) => (
                <tr key={key} className="text-fg-muted">
                  <td className="py-0.5">{label}</td>
                  <td className="py-0.5 text-right">{fmt.eurDelta(f.extra_cost?.[key] ?? 0)}</td>
                </tr>
              ))}
              <tr className="border-t border-line font-semibold text-fg">
                <td className="py-0.5">Gesamt</td>
                <td className="py-0.5 text-right">{fmt.eurDelta(f.extra_cost?.total_eur ?? 0)}</td>
              </tr>
            </tbody>
          </table>
          {f.breaks.length > 0 && (
            <p className="mt-2 text-[11px] text-fg-subtle">
              Prognostizierte Pausen:{" "}
              {f.breaks
                .map((b) => `${fmt.clock(b.start)} (${Math.round(b.minutes)} min)`)
                .join(", ")}
            </p>
          )}
        </div>
      </div>
      <p className="text-[11px] text-fg-subtle">
        Schätzung: Luftlinie × Umwegfaktor bei planmäßiger Durchschnittsgeschwindigkeit, ohne
        Verkehrslage und ohne kostenpflichtige Routenabfrage. Kraftstoff, Maut und streckenabhängige
        Fahrzeugkosten proportional zur Mehrstrecke, Personal = Mehrarbeitszeit × Stundensatz.
        Planzeiten bleiben verbindlich; Lenk- und Arbeitszeiten sind Schätzungen, kein
        Tachographennachweis.
      </p>
    </section>
  );
}
