"use client";

import { ArrowDownRight, ArrowUpRight, Minus, SlidersHorizontal } from "lucide-react";
import { useState } from "react";

import { Dialog, Popover } from "@/components/ui/Overlay";
import { Pill } from "@/components/ui/Pill";
import { Sparkline } from "@/components/ui/Sparkline";
import { Skeleton } from "@/components/ui/States";
import { t, type MessageKey } from "@/i18n";
import { KPI_META, deltaTone, formatDelta, formatKpiValue, kpiSubline } from "@/lib/tms/kpiMeta";
import { TONE_CLASSES, kpiTone } from "@/lib/tms/status";
import type { Kpi } from "@/lib/tms/types";
import { usePersistentState } from "@/lib/usePersistentState";

const label = (id: string) => t(`kpi.${id}` as MessageKey);

function KpiTile({ kpi, onOpen }: { kpi: Kpi; onOpen: () => void }) {
  const tone = kpiTone(kpi.status);
  const delta = formatDelta(kpi);
  const dTone = deltaTone(kpi);
  const DeltaIcon =
    !kpi.delta || Math.abs(kpi.delta.absolute) < 1e-9
      ? Minus
      : kpi.delta.absolute > 0
        ? ArrowUpRight
        : ArrowDownRight;
  const sub = kpiSubline(kpi);
  return (
    <button
      type="button"
      onClick={onOpen}
      className="group flex min-w-0 flex-col gap-2 rounded-2xl border border-line bg-surface p-3.5 text-left shadow-card transition hover:-translate-y-px hover:border-line-strong focus-visible:ring-2 focus-visible:ring-accent/40 focus-visible:outline-none"
    >
      <span className="flex items-center gap-2">
        <span
          className={`h-1.5 w-1.5 shrink-0 rounded-full ${TONE_CLASSES[tone].dot}`}
          aria-hidden
        />
        <span className="truncate text-xs font-medium text-fg-muted">{label(kpi.id)}</span>
      </span>
      <span className="flex items-end justify-between gap-2">
        <span className="text-xl leading-none font-semibold tracking-tight whitespace-nowrap text-fg tabular-nums">
          {formatKpiValue(kpi)}
        </span>
        {kpi.sparkline.length > 1 && (
          <Sparkline
            values={kpi.sparkline}
            tone={tone === "idle" ? "accent" : tone}
            width={64}
            height={22}
          />
        )}
      </span>
      <span className="flex min-h-4 items-center gap-2 text-[11px] text-fg-subtle">
        {delta && (
          <span
            className={`inline-flex shrink-0 items-center gap-0.5 font-medium whitespace-nowrap ${TONE_CLASSES[dTone].text}`}
            title="Veränderung zum letzten Betriebstag"
          >
            <DeltaIcon className="h-3 w-3" aria-hidden />
            {delta}
          </span>
        )}
        {sub && <span className="truncate">{sub}</span>}
      </span>
    </button>
  );
}

function KpiDetail({
  kpi,
  day,
  onClose,
  onAction,
}: {
  kpi: Kpi;
  day: string;
  onClose: () => void;
  onAction: (action: string) => void;
}) {
  const meta = KPI_META[kpi.id];
  const days = kpi.sparkline.map((_, i, arr) => {
    const d = new Date(`${day}T12:00:00`);
    d.setDate(d.getDate() - (arr.length - 1 - i));
    return d;
  });
  const dayFmt = new Intl.DateTimeFormat("de-DE", {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
  });
  return (
    <Dialog open onClose={onClose} title={label(kpi.id)}>
      <div className="flex flex-col gap-4 text-sm">
        <div className="flex items-end gap-3">
          <span className="text-3xl font-semibold tracking-tight text-fg tabular-nums">
            {formatKpiValue(kpi)}
          </span>
          <Pill tone={kpiTone(kpi.status)}>
            {kpi.status === "good"
              ? "im Ziel"
              : kpi.status === "warning"
                ? "Beobachten"
                : kpi.status === "critical"
                  ? "Handlungsbedarf"
                  : "Information"}
          </Pill>
        </div>
        {kpi.sparkline.length > 1 && (
          <div>
            <p className="mb-2 text-xs font-medium text-fg-subtle">Verlauf der letzten 14 Tage</p>
            <Sparkline
              values={kpi.sparkline}
              width={420}
              height={72}
              tone="accent"
              label="Verlauf"
            />
            <ul className="mt-2 grid grid-cols-7 gap-1 text-[10px] text-fg-subtle">
              {kpi.sparkline.slice(-7).map((v, i) => {
                const d = days[days.length - 7 + i];
                return (
                  <li
                    key={d?.toISOString() ?? i}
                    className="rounded-md bg-surface-2 px-1 py-1 text-center"
                  >
                    <span className="block">{d ? dayFmt.format(d) : ""}</span>
                    <span className="block font-medium text-fg-muted tabular-nums">
                      {v === null ? "–" : formatKpiValue({ unit: kpi.unit, value: v })}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
        <dl className="grid gap-2 text-xs">
          {kpi.plan !== null && (
            <div className="flex justify-between gap-4">
              <dt className="text-fg-subtle">Soll (Plan)</dt>
              <dd className="text-fg tabular-nums">
                {formatKpiValue({ unit: kpi.unit, value: kpi.plan })}
              </dd>
            </div>
          )}
          {kpi.target !== null && (
            <div className="flex justify-between gap-4">
              <dt className="text-fg-subtle">Zielwert</dt>
              <dd className="text-fg tabular-nums">
                {formatKpiValue({ unit: kpi.unit, value: kpi.target })}
              </dd>
            </div>
          )}
          {formatDelta(kpi) && (
            <div className="flex justify-between gap-4">
              <dt className="text-fg-subtle">Veränderung zum letzten Betriebstag</dt>
              <dd className="text-fg tabular-nums">{formatDelta(kpi)}</dd>
            </div>
          )}
        </dl>
        {meta && (
          <div className="rounded-xl border border-line bg-surface-2 p-3 text-xs">
            <p className="font-medium text-fg">Berechnung</p>
            <p className="mt-1 text-fg-muted">{meta.formula}</p>
            <p className="mt-2 font-medium text-fg">Datenbasis</p>
            <p className="mt-1 text-fg-muted">{meta.basis}</p>
          </div>
        )}
        {meta?.action && (
          <button
            type="button"
            onClick={() => {
              onAction(meta.action ?? "");
              onClose();
            }}
            className="self-start rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-on-accent hover:bg-accent-hover"
          >
            {meta.action === "critical"
              ? "Kritische Touren in der Tabelle anzeigen"
              : meta.action === "orders"
                ? "Zum Auftragsmanagement"
                : "Touren in der Tabelle anzeigen"}
          </button>
        )}
      </div>
    </Dialog>
  );
}

export function KpiGrid({
  kpis,
  day,
  loading,
  onAction,
}: {
  kpis: Kpi[] | undefined;
  day: string | undefined;
  loading: boolean;
  onAction: (action: string) => void;
}) {
  const allIds = kpis?.map((k) => k.id) ?? [];
  const [hidden, setHidden] = usePersistentState<string[]>("tms:kpi-hidden", []);
  const [configOpen, setConfigOpen] = useState(false);
  const [detail, setDetail] = useState<string | null>(null);
  const visible = (kpis ?? []).filter((k) => !hidden.includes(k.id));
  const detailKpi = kpis?.find((k) => k.id === detail);

  return (
    <section aria-label="Kennzahlen" className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <h2 className="text-xs font-semibold tracking-wide text-fg-subtle uppercase">
          Kennzahlen heute
        </h2>
        <div className="relative ml-auto">
          <button
            type="button"
            onClick={() => setConfigOpen((o) => !o)}
            aria-expanded={configOpen}
            className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs text-fg-subtle hover:bg-surface-2 hover:text-fg"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden /> Kacheln anpassen
          </button>
          <Popover open={configOpen} onClose={() => setConfigOpen(false)} className="w-64">
            <p className="border-b border-line px-4 py-2.5 text-xs font-semibold text-fg">
              Sichtbare Kennzahlen
            </p>
            <ul className="max-h-80 overflow-y-auto py-1">
              {allIds.map((id) => (
                <li key={id}>
                  <label className="flex cursor-pointer items-center gap-2.5 px-4 py-1.5 text-sm text-fg-muted hover:bg-surface-2">
                    <input
                      type="checkbox"
                      checked={!hidden.includes(id)}
                      onChange={(e) =>
                        setHidden(
                          e.target.checked ? hidden.filter((h) => h !== id) : [...hidden, id],
                        )
                      }
                      className="accent-[var(--accent)]"
                    />
                    {label(id)}
                  </label>
                </li>
              ))}
            </ul>
            <button
              type="button"
              onClick={() => setHidden([])}
              className="w-full border-t border-line px-4 py-2 text-left text-xs text-accent-text hover:bg-surface-2"
            >
              Alle anzeigen
            </button>
          </Popover>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-[repeat(auto-fill,minmax(188px,1fr))]">
        {loading &&
          Array.from({ length: 13 }, (_, i) => (
            <Skeleton key={i} className="h-[104px] rounded-2xl" />
          ))}
        {visible.map((kpi) => (
          <KpiTile key={kpi.id} kpi={kpi} onOpen={() => setDetail(kpi.id)} />
        ))}
      </div>
      {detailKpi && day && (
        <KpiDetail kpi={detailKpi} day={day} onClose={() => setDetail(null)} onAction={onAction} />
      )}
    </section>
  );
}
