"use client";

import { ArrowDown, ArrowUp, ChevronsUpDown, Download, Search } from "lucide-react";
import { useMemo, useState } from "react";

import { Pill } from "@/components/ui/Pill";
import { Progress } from "@/components/ui/Progress";
import { EmptyState } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { downloadCsv } from "@/lib/tms/export";
import { fmt } from "@/lib/tms/format";
import { liveTone, windowTone } from "@/lib/tms/status";
import type { TourRow } from "@/lib/tms/types";

export type TourFilter = "all" | "active" | "critical" | "risk" | "planned" | "completed";

const FILTERS: { value: TourFilter; label: string }[] = [
  { value: "all", label: "Alle" },
  { value: "active", label: "Unterwegs" },
  { value: "critical", label: "Kritisch" },
  { value: "risk", label: "Risiko" },
  { value: "planned", label: "Geplant" },
  { value: "completed", label: "Abgeschlossen" },
];

type SortKey =
  | "number"
  | "driver"
  | "planned_start"
  | "planned_end"
  | "eta_end"
  | "progress"
  | "distance_km"
  | "planned_cost"
  | "estimated_cost"
  | "remaining"
  | "delay";

const SORTERS: Record<SortKey, (t: TourRow) => string | number> = {
  number: (t) => t.number,
  driver: (t) => t.driver?.name ?? "",
  planned_start: (t) => t.planned_start,
  planned_end: (t) => t.planned_end,
  eta_end: (t) => t.eta_end ?? "9999",
  progress: (t) => t.progress,
  distance_km: (t) => t.distance_km,
  planned_cost: (t) => t.planned_cost,
  estimated_cost: (t) => t.estimated_cost,
  remaining: (t) => Math.min(t.remaining_drive_block_minutes, t.remaining_drive_day_minutes),
  delay: (t) => t.delay_minutes,
};

function matches(filter: TourFilter, t: TourRow) {
  switch (filter) {
    case "active":
      return t.status === "in_progress" || t.status === "aborted";
    case "critical":
      return t.state === "critical";
    case "risk":
      return t.state === "risk" || t.state === "no_signal";
    case "planned":
      return t.state === "planned";
    case "completed":
      return t.status === "completed";
    default:
      return true;
  }
}

export function exportTours(tours: TourRow[], day: string) {
  downloadCsv(`touren-${day}.csv`, [
    [
      "Tour",
      "Status",
      "Fahrer",
      "Fahrzeug",
      "Start",
      "Ziel",
      "Abfahrt (Plan)",
      "Ankunft (Plan)",
      "ETA",
      "Fortschritt %",
      "Entfernung km",
      "Plankosten €",
      "Ist/Prognose €",
      "Verspätung min",
      "Zeitfenster",
      "Datenquelle",
    ],
    ...tours.map((t) => [
      t.number,
      statusLabel("live", t.state),
      t.driver?.name,
      t.vehicle?.plate,
      t.start.city,
      t.end.city,
      fmt.clock(t.planned_start),
      fmt.clock(t.planned_end),
      fmt.clock(t.eta_end),
      Math.round(t.progress * 100),
      t.distance_km,
      t.planned_cost,
      t.estimated_cost,
      Math.round(t.delay_minutes),
      statusLabel("window", t.window_status),
      t.simulated ? "Demo (simuliert)" : "Produktiv",
    ]),
  ]);
}

export function ToursTable({
  tours,
  day,
  filter,
  onFilter,
  onOpen,
  selectedId,
}: {
  tours: TourRow[];
  day: string;
  filter: TourFilter;
  onFilter: (f: TourFilter) => void;
  onOpen: (id: string) => void;
  selectedId: string | null;
}) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "planned_start", dir: 1 });
  const [checked, setChecked] = useState<Set<string>>(new Set());

  const rows = useMemo(() => {
    const q = query.trim().toLocaleLowerCase("de-DE");
    const fn = SORTERS[sort.key];
    return tours
      .filter((t) => matches(filter, t))
      .filter(
        (t) =>
          !q ||
          `${t.number} ${t.driver?.name ?? ""} ${t.vehicle?.plate ?? ""} ${t.start.city} ${t.stops
            .map((s) => s.city)
            .join(" ")}`
            .toLocaleLowerCase("de-DE")
            .includes(q),
      )
      .sort((a, b) => {
        const x = fn(a);
        const y = fn(b);
        return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
      });
  }, [tours, filter, query, sort]);

  const counts = useMemo(() => {
    const c = {} as Record<TourFilter, number>;
    for (const f of FILTERS) c[f.value] = tours.filter((t) => matches(f.value, t)).length;
    return c;
  }, [tours]);

  const header = (key: SortKey | null, label: string, align: "left" | "right" = "left") => {
    const active = key && sort.key === key;
    const Icon = active ? (sort.dir === 1 ? ArrowUp : ArrowDown) : ChevronsUpDown;
    return (
      <th
        scope="col"
        aria-sort={active ? (sort.dir === 1 ? "ascending" : "descending") : undefined}
        className={`px-3 py-2 font-medium whitespace-nowrap text-fg-subtle ${align === "right" ? "text-right" : "text-left"}`}
      >
        {key ? (
          <button
            type="button"
            onClick={() =>
              setSort((s) => ({ key, dir: s.key === key ? ((s.dir * -1) as 1 | -1) : 1 }))
            }
            className={`inline-flex items-center gap-1 hover:text-fg ${active ? "text-fg" : ""}`}
          >
            {label}
            <Icon className="h-3 w-3 opacity-70" aria-hidden />
          </button>
        ) : (
          label
        )}
      </th>
    );
  };

  const allChecked = rows.length > 0 && rows.every((r) => checked.has(r.id));

  return (
    <div className="flex flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
        <div className="flex flex-wrap gap-1">
          {FILTERS.map((f) => (
            <button
              key={f.value}
              type="button"
              aria-pressed={filter === f.value}
              onClick={() => onFilter(f.value)}
              className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                filter === f.value
                  ? "bg-surface-3 text-fg ring-1 ring-line-strong"
                  : "text-fg-subtle hover:bg-surface-2 hover:text-fg"
              }`}
            >
              {f.label} <span className="text-fg-subtle tabular-nums">{counts[f.value]}</span>
            </button>
          ))}
        </div>
        <div className="relative ml-auto">
          <Search
            className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-fg-subtle"
            aria-hidden
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Tour, Fahrer, Kennzeichen, Ort"
            aria-label="Touren durchsuchen"
            className="h-8 w-56 rounded-lg border border-line bg-surface-2 pr-2 pl-8 text-xs text-fg placeholder:text-fg-subtle focus:border-accent focus:outline-none"
          />
        </div>
        <button
          type="button"
          onClick={() =>
            exportTours(checked.size ? tours.filter((t) => checked.has(t.id)) : rows, day)
          }
          className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line px-2.5 text-xs text-fg-muted hover:bg-surface-2 hover:text-fg"
        >
          <Download className="h-3.5 w-3.5" aria-hidden />
          {checked.size ? `${checked.size} exportieren` : "CSV-Export"}
        </button>
      </div>
      <div className="max-h-[520px] overflow-auto">
        {rows.length === 0 ? (
          <EmptyState
            title="Keine Touren für diese Auswahl"
            hint="Filter oder Suchbegriff anpassen."
          />
        ) : (
          <table className="w-full min-w-[1180px] border-separate border-spacing-0 text-xs">
            <thead className="sticky top-0 z-10 bg-surface">
              <tr className="[&>th]:border-b [&>th]:border-line">
                <th scope="col" className="w-8 px-3 py-2">
                  <input
                    type="checkbox"
                    aria-label="Alle sichtbaren Touren auswählen"
                    checked={allChecked}
                    onChange={(e) =>
                      setChecked(e.target.checked ? new Set(rows.map((r) => r.id)) : new Set())
                    }
                    className="accent-[var(--accent)]"
                  />
                </th>
                {header("number", "Tour")}
                {header("delay", "Status")}
                {header("driver", "Fahrer / Fahrzeug")}
                {header(null, "Start → Ziel")}
                {header("planned_start", "Abfahrt")}
                {header("planned_end", "Ankunft Plan")}
                {header("eta_end", "ETA")}
                {header("progress", "Fortschritt")}
                {header("distance_km", "Strecke", "right")}
                {header("planned_cost", "Plankosten", "right")}
                {header("estimated_cost", "Ist/Prognose", "right")}
                {header("remaining", "Rest-Lenkzeit", "right")}
                {header(null, "Zeitfenster")}
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => {
                const selected = t.id === selectedId;
                const costDelta = t.estimated_cost - t.planned_cost;
                const remaining = Math.min(
                  t.remaining_drive_block_minutes,
                  t.remaining_drive_day_minutes,
                );
                return (
                  <tr
                    key={t.id}
                    onClick={() => onOpen(t.id)}
                    className={`cursor-pointer transition [&>td]:border-b [&>td]:border-line ${
                      selected ? "bg-accent-soft" : "hover:bg-surface-2"
                    }`}
                  >
                    <td className="px-3 py-2" onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        aria-label={`Tour ${t.number} auswählen`}
                        checked={checked.has(t.id)}
                        onChange={(e) => {
                          const next = new Set(checked);
                          if (e.target.checked) next.add(t.id);
                          else next.delete(t.id);
                          setChecked(next);
                        }}
                        className="accent-[var(--accent)]"
                      />
                    </td>
                    <td className="px-3 py-2 font-medium whitespace-nowrap text-fg">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpen(t.id);
                        }}
                        className="hover:text-accent-text hover:underline"
                      >
                        {t.number}
                      </button>
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <Pill tone={liveTone(t.state)}>
                        {statusLabel("live", t.state)}
                        {t.delay_minutes >= 5 &&
                          t.status !== "completed" &&
                          ` +${Math.round(t.delay_minutes)}′`}
                      </Pill>
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <span className="block text-fg">{t.driver?.name ?? "–"}</span>
                      <span className="block text-fg-subtle">
                        {t.vehicle?.plate} · {t.vehicle?.type}
                      </span>
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap text-fg-muted">
                      {t.start.city} → {t.stops_total} Stopps → {t.end.city}
                    </td>
                    <td className="px-3 py-2 text-fg-muted tabular-nums">
                      {fmt.clock(t.planned_start)}
                    </td>
                    <td className="px-3 py-2 text-fg-muted tabular-nums">
                      {fmt.clock(t.planned_end)}
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      <span className={t.delay_minutes >= 10 ? "text-warn-text" : "text-fg"}>
                        {t.status === "aborted" ? "offen" : fmt.clock(t.eta_end)}
                      </span>
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex w-28 items-center gap-2">
                        <Progress
                          value={t.progress * 100}
                          tone={liveTone(t.state) === "idle" ? "accent" : liveTone(t.state)}
                          label={`Fortschritt ${t.number}`}
                          className="flex-1"
                        />
                        <span className="w-9 text-right text-fg-subtle tabular-nums">
                          {t.stops_done}/{t.stops_total}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right text-fg-muted tabular-nums">
                      {fmt.km(t.distance_km)}
                    </td>
                    <td className="px-3 py-2 text-right text-fg-muted tabular-nums">
                      {fmt.eur(t.planned_cost)}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">
                      <span className="text-fg">{fmt.eur(t.estimated_cost)}</span>
                      {Math.abs(costDelta) >= 1 && (
                        <span
                          className={`block text-[10px] ${costDelta > 0 ? "text-bad-text" : "text-good-text"}`}
                        >
                          {costDelta > 0 ? "+" : "−"}
                          {fmt.eur(Math.abs(costDelta))}
                        </span>
                      )}
                    </td>
                    <td
                      className={`px-3 py-2 text-right tabular-nums ${
                        t.status === "completed" || t.status === "assigned"
                          ? "text-fg-subtle"
                          : remaining < 45
                            ? "text-warn-text"
                            : "text-fg-muted"
                      }`}
                      title="Geschätzt bis zur nächsten Pflichtpause bzw. Tageslenkzeit (keine Tachographendaten)"
                    >
                      {fmt.minutes(remaining)}
                    </td>
                    <td className="px-3 py-2">
                      {t.status === "assigned" ? (
                        <span className="text-fg-subtle">–</span>
                      ) : (
                        <Pill tone={windowTone(t.window_status)} dot={false}>
                          {statusLabel("window", t.window_status)}
                          {t.window_violations > 0 && ` (${t.window_violations})`}
                        </Pill>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
