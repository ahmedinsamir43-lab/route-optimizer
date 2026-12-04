"use client";

import {
  AlertTriangle,
  BedDouble,
  ChevronDown,
  Coffee,
  Hourglass,
  Scale,
  Truck,
  Wrench,
} from "lucide-react";
import { useEffect, useState } from "react";

import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { fmt } from "@/lib/tms/format";
import { useCachedResource } from "@/lib/tms/hooks";
import { DUTY_ACTIVITY } from "@/lib/tms/labels";
import { pendingDuty, submit, useOutbox } from "@/lib/tms/outbox";
import type { DutyActivity, DutyCheck, DutyStatus, Meta } from "@/lib/tms/types";

/** Farben der Tätigkeiten (Ruhe/Pause neutral, Arbeitszeiten farbig; keine Statusfarben). */
export const DUTY_COLOR: Record<string, string> = {
  driving: "#3b82f6",
  work: "#8b5cf6",
  available: "#14b8a6",
  break: "#94a3b8",
  rest: "#475569",
  unknown: "#334155",
};

const BUTTONS: { value: DutyActivity; icon: typeof Truck }[] = [
  { value: "driving", icon: Truck },
  { value: "work", icon: Wrench },
  { value: "available", icon: Hourglass },
  { value: "break", icon: Coffee },
  { value: "rest", icon: BedDouble },
];

const STATE_TONE = { ok: "good", warn: "warn", violation: "bad" } as const;
const STATE_TEXT = { ok: "eingehalten", warn: "Grenze nah", violation: "überschritten" } as const;

function hm(minutes: number) {
  const m = Math.max(0, Math.round(minutes));
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")} h`;
}

function Meter({ check }: { check: DutyCheck }) {
  const share = Math.min(1, check.value_minutes / Math.max(1, check.limit_minutes));
  const bar =
    check.state === "violation" ? "bg-bad" : check.state === "warn" ? "bg-warn" : "bg-accent";
  return (
    <li className="flex flex-col gap-1">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="text-fg-muted">{check.label}</span>
        <span className="font-medium text-fg tabular-nums">
          {hm(check.value_minutes)}{" "}
          <span className="text-fg-subtle">/ {hm(check.limit_minutes)}</span>
        </span>
      </div>
      <div
        className="h-1.5 overflow-hidden rounded-full bg-surface-2"
        role="meter"
        aria-label={check.label}
        aria-valuemin={0}
        aria-valuemax={check.limit_minutes}
        aria-valuenow={Math.round(check.value_minutes)}
        aria-valuetext={`${hm(check.value_minutes)} von ${hm(check.limit_minutes)}, ${STATE_TEXT[check.state]}`}
      >
        <div className={`h-full rounded-full ${bar}`} style={{ width: `${share * 100}%` }} />
      </div>
      <p className="flex flex-wrap justify-between gap-x-2 text-[10px] text-fg-subtle">
        <span>
          {check.state === "violation" ? (
            <span className="font-medium text-bad-text">Überschritten · </span>
          ) : check.state === "warn" ? (
            <span className="font-medium text-warn-text">
              Noch {hm(check.remaining_minutes)} ·{" "}
            </span>
          ) : null}
          {check.hint}
        </span>
        <span>{check.basis}</span>
      </p>
    </li>
  );
}

function Timeline({ duty }: { duty: DutyStatus }) {
  const end = new Date(duty.at).getTime();
  const start = end - 24 * 3600_000;
  const span = end - start;
  const used = Array.from(new Set(duty.timeline.map((t) => t.activity)));
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-[11px] font-medium text-fg-muted">Letzte 24 Stunden</p>
      <div
        className="relative h-4 overflow-hidden rounded-md bg-surface-2"
        role="img"
        aria-label={duty.timeline
          .map(
            (t) =>
              `${DUTY_ACTIVITY[t.activity] ?? t.activity} ${fmt.clock(t.start)}–${fmt.clock(t.end)}`,
          )
          .join(", ")}
      >
        {duty.timeline.map((t) => {
          const a = Math.max(start, new Date(t.start).getTime());
          const b = Math.min(end, new Date(t.end).getTime());
          if (b <= a) return null;
          return (
            <span
              key={t.start}
              title={`${DUTY_ACTIVITY[t.activity] ?? t.activity}: ${fmt.clock(t.start)}–${fmt.clock(t.end)}`}
              className="absolute inset-y-0 border-l-2 border-surface"
              style={{
                left: `${((a - start) / span) * 100}%`,
                width: `max(3px, ${((b - a) / span) * 100}%)`,
                background: DUTY_COLOR[t.activity] ?? DUTY_COLOR.unknown,
              }}
            />
          );
        })}
      </div>
      <div className="flex justify-between text-[10px] text-fg-subtle tabular-nums">
        <span>{fmt.clock(new Date(start).toISOString())}</span>
        <span>jetzt</span>
      </div>
      <ul className="flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-fg-muted">
        {used.map((a) => (
          <li key={a} className="inline-flex items-center gap-1">
            <span
              className="h-2 w-2 rounded-sm"
              style={{ background: DUTY_COLOR[a] ?? DUTY_COLOR.unknown }}
              aria-hidden
            />
            {DUTY_ACTIVITY[a] ?? a}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * Lenk- und Ruhezeiten des Fahrers (VO (EG) Nr. 561/2006, ArbZG) aus dem
 * Tätigkeitsprotokoll der Fahrer-App. Orientierungswerte; maßgeblich ist der Fahrtenschreiber.
 */
export function DutyPanel({
  query,
  cacheKey,
  readOnly = false,
  defaultOpen = false,
}: {
  /** z. B. "" (Fahrer) oder "?driver_id=F-001" (Disposition) */
  query: string;
  cacheKey: string | null;
  readOnly?: boolean;
  defaultOpen?: boolean;
}) {
  const res = useCachedResource<{ meta: Meta; duty: DutyStatus }>(
    `driver/duty${query}`,
    30_000,
    cacheKey,
  );
  const outbox = useOutbox();
  const [open, setOpen] = useState(defaultOpen);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const duty = res.data?.duty;
  const reloadDuty = res.reload;
  useEffect(() => {
    // Tourereignisse ändern die Tätigkeit: nach jeder Übertragung neu laden
    if (!readOnly && outbox.lastSync) reloadDuty();
  }, [readOnly, outbox.lastSync, reloadDuty]);
  const pending = readOnly ? null : pendingDuty(outbox.items);
  const activity = pending?.activity ?? duty?.activity ?? null;
  const since = pending?.at ?? duty?.activity_since ?? null;

  const choose = async (value: DutyActivity) => {
    setBusy(value);
    setMessage(null);
    const r = await submit(
      `driver/duty${query}`,
      { activity: value },
      { type: "duty", activity: value },
      `Tätigkeit: ${DUTY_ACTIVITY[value]}`,
    );
    setBusy(null);
    if (r.status === "rejected") setMessage(r.message);
    else if (r.status === "sent") res.reload();
  };

  if (!duty) {
    return (
      <section className="rounded-2xl border border-line bg-surface p-4 text-xs text-fg-subtle">
        {res.error
          ? `Lenk- und Ruhezeiten nicht verfügbar: ${res.error}`
          : "Lenk- und Ruhezeiten werden geladen …"}
      </section>
    );
  }

  const block = duty.checks.find((c) => c.key === "drive_block");
  const day = duty.checks.find((c) => c.key === "drive_day");
  const worst = duty.violations.length
    ? "violation"
    : duty.checks.some((c) => c.state === "warn") || duty.daily_rest.state === "warn"
      ? "warn"
      : "ok";
  const restReduced = duty.daily_rest.latest_start_reduced;
  const restRegular = duty.daily_rest.latest_start_regular;

  return (
    <section
      className="flex flex-col gap-3 rounded-2xl border border-line bg-surface p-4"
      aria-labelledby="duty-title"
    >
      <div className="flex items-center gap-2">
        <Scale className="h-4 w-4 text-fg-muted" aria-hidden />
        <h2 id="duty-title" className="flex-1 text-sm font-semibold text-fg">
          Lenk- und Ruhezeiten
        </h2>
        {duty.simulated && <SimulatedBadge />}
        <Pill tone={STATE_TONE[worst]}>
          {worst === "ok" ? "eingehalten" : worst === "warn" ? "Achtung" : "Verstoß"}
        </Pill>
      </div>

      {!readOnly && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-fg-muted">Aktuelle Tätigkeit</p>
          <div className="grid grid-cols-5 gap-1.5">
            {BUTTONS.map(({ value, icon: Icon }) => (
              <button
                key={value}
                type="button"
                disabled={busy !== null}
                aria-pressed={activity === value}
                onClick={() => void choose(value)}
                className={`flex min-h-14 flex-col items-center justify-center gap-1 rounded-xl border px-0.5 py-2 text-[10.5px] leading-tight font-medium ${activity === value ? "border-accent bg-accent-soft text-accent-text" : "border-line text-fg-muted hover:bg-surface-2"}`}
              >
                <Icon className="h-4 w-4" aria-hidden />
                {DUTY_ACTIVITY[value]}
              </button>
            ))}
          </div>
        </div>
      )}
      <p className="text-xs text-fg-muted">
        {readOnly ? "Tätigkeit: " : ""}
        <strong className="text-fg">{DUTY_ACTIVITY[activity ?? ""] ?? "nicht erfasst"}</strong>
        {since && ` seit ${fmt.clock(since)}`}
        {pending
          ? " · wird übertragen"
          : duty.activity_source === "tour"
            ? " · automatisch aus Tourereignis"
            : duty.activity_source === "dispatch"
              ? " · von der Disposition gesetzt"
              : ""}
      </p>
      {message && (
        <p role="alert" className="text-xs text-bad-text">
          {message}
        </p>
      )}

      {duty.in_daily_rest ? (
        <p className="rounded-xl bg-surface-2/70 px-3 py-2 text-xs text-fg-muted">
          Tägliche Ruhezeit läuft seit {hm(duty.rest_running_minutes)}
          {duty.rest_running_minutes < 660 &&
            ` – regulär 11 h erreicht um ${fmt.clock(new Date(new Date(duty.at).getTime() + (660 - duty.rest_running_minutes) * 60_000).toISOString())}`}
          .
        </p>
      ) : (
        block && (
          <div
            className={`rounded-xl px-3 py-2 text-xs ${block.state === "violation" ? "bg-bad-soft text-bad-text" : block.state === "warn" ? "bg-warn-soft text-warn-text" : "bg-surface-2/70 text-fg-muted"}`}
          >
            {block.state === "violation" ? (
              <>
                <AlertTriangle className="mr-1 inline h-3.5 w-3.5" aria-hidden />
                Fahrtunterbrechung überfällig: jetzt {block.break_minutes} min Pause einlegen.
              </>
            ) : (
              <>
                Noch <strong className="text-fg">{hm(block.remaining_minutes)}</strong> Lenkzeit bis
                zur Pause ({block.break_minutes} min)
                {block.due_at ? `, spätestens um ${fmt.clock(block.due_at)}` : ""}.
              </>
            )}
            {day && <> Tageslenkzeit noch {hm(day.remaining_minutes)}.</>}
          </div>
        )
      )}

      {restRegular && (
        <p
          className={`text-xs ${duty.daily_rest.state === "violation" ? "text-bad-text" : duty.daily_rest.state === "warn" ? "text-warn-text" : "text-fg-muted"}`}
        >
          Tägliche Ruhezeit spätestens beginnen:{" "}
          {restReduced ? (
            <>
              <strong className="tabular-nums">{fmt.clock(restReduced)}</strong> (9 h, reduziert –
              noch {3 - duty.daily_rest.reduced_used}× bis zur Wochenruhe) bzw.{" "}
              <strong className="tabular-nums">{fmt.clock(restRegular)}</strong> (11 h)
            </>
          ) : (
            <>
              <strong className="tabular-nums">{fmt.clock(restRegular)}</strong> (11 h; reduzierte
              Ruhezeiten ausgeschöpft)
            </>
          )}
          {duty.shift_start_assumed && " · Schichtbeginn angenommen (Protokoll zu kurz)"}
        </p>
      )}

      {duty.violations.length > 0 && (
        <ul className="flex flex-col gap-1 rounded-xl border border-bad/40 bg-bad-soft px-3 py-2 text-xs text-bad-text">
          {duty.violations.map((v) => (
            <li key={v} className="flex items-start gap-1.5">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden /> {v}
            </li>
          ))}
        </ul>
      )}

      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 self-start text-xs font-medium text-accent-text"
      >
        <ChevronDown
          className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`}
          aria-hidden
        />
        {open ? "Weniger anzeigen" : "Alle Grenzwerte und Verlauf"}
      </button>

      {open && (
        <div className="flex flex-col gap-4">
          <ul className="flex flex-col gap-3">
            {duty.checks.map((c) => (
              <Meter key={c.key} check={c} />
            ))}
          </ul>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
            <dt className="text-fg-subtle">Schichtbeginn</dt>
            <dd className="text-right text-fg tabular-nums">{fmt.dateTime(duty.shift_start)}</dd>
            <dt className="text-fg-subtle">Letzte tägliche Ruhezeit</dt>
            <dd className="text-right text-fg tabular-nums">
              {duty.daily_rest.last_minutes !== null
                ? hm(duty.daily_rest.last_minutes)
                : "unbekannt"}
            </dd>
            <dt className="text-fg-subtle">Wöchentliche Ruhezeit spätestens</dt>
            <dd className="text-right text-fg tabular-nums">
              {duty.weekly_rest.latest_start
                ? fmt.dateTime(duty.weekly_rest.latest_start)
                : "unbekannt"}
            </dd>
            <dt className="text-fg-subtle">Heute: Lenken / Arbeit / Bereitschaft</dt>
            <dd className="text-right text-fg tabular-nums">
              {hm(duty.totals.driving)} / {hm(duty.totals.work)} / {hm(duty.totals.available)}
            </dd>
            <dt className="text-fg-subtle">Pausen heute (≥ 15 min)</dt>
            <dd className="text-right text-fg tabular-nums">{hm(duty.totals.breaks)}</dd>
          </dl>
          <Timeline duty={duty} />
          <p className="text-[10px] text-fg-subtle">
            Protokoll seit {fmt.dateTime(duty.coverage_since)}. Grundlagen: {duty.daily_rest.basis};{" "}
            {duty.weekly_rest.basis}.
          </p>
        </div>
      )}

      <p className="text-[10px] leading-snug text-fg-subtle">
        Orientierungswerte aus dem Tätigkeitsprotokoll der App
        {res.stale && res.updatedAt ? ` (Stand ${fmt.clock(res.updatedAt)}, offline)` : ""}.
        Maßgeblich sind die Aufzeichnungen des Fahrtenschreibers (VO (EU) Nr. 165/2014); keine
        Rechtsberatung. Tourereignisse setzen die Tätigkeit automatisch, bitte bei Abweichungen
        selbst korrigieren.
      </p>
    </section>
  );
}
