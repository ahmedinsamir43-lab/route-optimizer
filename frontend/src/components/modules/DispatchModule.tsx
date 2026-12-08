"use client";

import {
  CalendarRange,
  ChevronLeft,
  ChevronRight,
  ListChecks,
  Pencil,
  Plus,
  Trash2,
  Wand2,
} from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { PageHeader } from "@/components/shell/AppShell";
import { ProposalView } from "@/components/tms/ProposalView";
import { TourActions } from "@/components/tms/TourActions";
import { Card } from "@/components/ui/Card";
import { Button, Input, Select } from "@/components/ui/Form";
import { Dialog, Drawer } from "@/components/ui/Overlay";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource, useToast } from "@/lib/tms/hooks";
import {
  PRIORITY,
  STOP_STATUS,
  TOUR_STATUS_TONE,
  addDays,
  berlinDate,
  dayLabel,
} from "@/lib/tms/labels";
import { liveTone, TONE_CLASSES } from "@/lib/tms/status";
import { useSession } from "@/lib/tms/session";
import type { DispatchData, Proposal, TourRow } from "@/lib/tms/types";
import { TourBuilder } from "./TourBuilder";

const FROM_H = 0;
const TO_H = 24;
const SPAN_MIN = (TO_H - FROM_H) * 60;
const LABEL_PX = 208; // Breite der Ressourcenspalte (w-52)

function minuteOfDay(iso: string): number {
  const parts = new Intl.DateTimeFormat("de-DE", {
    timeZone: "Europe/Berlin",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(iso));
  const h = Number(parts.find((p) => p.type === "hour")?.value ?? 0);
  const m = Number(parts.find((p) => p.type === "minute")?.value ?? 0);
  return h * 60 + m;
}

function pos(iso: string, day: string): number {
  const d = berlinDate(iso);
  let m = minuteOfDay(iso);
  if (d < day) m = 0;
  if (d > day) m = 24 * 60;
  return Math.min(100, Math.max(0, ((m - FROM_H * 60) / SPAN_MIN) * 100));
}

function hhmmToPct(hhmm: string): number {
  const [h, m] = hhmm.split(":").map(Number);
  return Math.min(100, Math.max(0, ((h * 60 + m - FROM_H * 60) / SPAN_MIN) * 100));
}

/** Schichtbalken; eine Schicht über Mitternacht wird in zwei Abschnitte geteilt. */
function shiftSegments(start: string, end: string): [number, number][] {
  const a = hhmmToPct(start);
  const b = hhmmToPct(end);
  if (b > a) return [[a, b]];
  return [
    [a, 100],
    [0, b],
  ];
}

function barTone(t: TourRow) {
  if (t.stored_status === "draft") return TONE_CLASSES.violet;
  if (t.stored_status === "cancelled") return TONE_CLASSES.idle;
  if (!t.started) return TONE_CLASSES.accent;
  return TONE_CLASSES[liveTone(t.state) === "idle" ? "accent" : liveTone(t.state)];
}

function Gantt({
  data,
  mode,
  depot,
  selected,
  nowIso,
  onSelect,
}: {
  data: DispatchData;
  mode: "vehicle" | "driver";
  depot: string;
  selected: string | null;
  nowIso: string;
  onSelect: (id: string) => void;
}) {
  const tours = data.tours.filter((t) => t.stored_status !== "cancelled");
  const rows =
    mode === "vehicle"
      ? data.vehicles
          .filter((v) => v.active && (!depot || v.depot_id === depot))
          .map((v) => ({
            id: v.id,
            label: v.plate,
            sub: `${v.type} · ${v.pallets} Pal.`,
            blocked:
              v.availability === "maintenance"
                ? "Wartung"
                : v.availability === "breakdown"
                  ? "Ausfall"
                  : null,
            shift: null as null | [string, string],
            tours: tours.filter((t) => t.vehicle?.id === v.id),
          }))
      : data.drivers
          .filter((d) => d.active && (!depot || d.depot_id === depot))
          .map((d) => ({
            id: d.id,
            label: d.name,
            sub: `${d.license_classes.join("/")} · Schicht ${d.shift_start}–${d.shift_end}`,
            blocked: d.absence ? `Abwesend: ${d.absence}` : null,
            shift: [d.shift_start, d.shift_end] as [string, string],
            tours: tours.filter((t) => t.driver?.id === d.id),
          }));
  const nowPct = berlinDate(nowIso) === data.date ? pos(nowIso, data.date) : null;
  // 24-h-Zeitleiste: beim Öffnen bzw. Tageswechsel zur aktuellen Uhrzeit scrollen
  const scroller = useRef<HTMLDivElement>(null);
  const scrolledFor = useRef<string | null>(null);
  useEffect(() => {
    const el = scroller.current;
    if (!el || scrolledFor.current === data.date) return;
    scrolledFor.current = data.date;
    if (nowPct === null) return;
    const track = el.scrollWidth - LABEL_PX;
    el.scrollLeft = Math.max(0, LABEL_PX + (track * nowPct) / 100 - el.clientWidth / 2);
  }, [data.date, nowPct]);
  const hours = Array.from({ length: TO_H - FROM_H + 1 }, (_, i) => FROM_H + i);

  return (
    <div ref={scroller} className="overflow-x-auto">
      <div className="min-w-[1240px]">
        <div className="flex border-b border-line text-[10px] text-fg-subtle">
          <div className="sticky left-0 z-30 w-52 shrink-0 bg-surface px-3 py-1.5">
            {mode === "vehicle" ? "Fahrzeug" : "Fahrer"}
          </div>
          <div className="relative h-6 flex-1">
            {hours
              .filter((h) => h % 2 === 0)
              .map((h) => (
                <span
                  key={h}
                  className="absolute top-1.5 -translate-x-1/2 tabular-nums"
                  style={{ left: `${((h - FROM_H) / (TO_H - FROM_H)) * 100}%` }}
                >
                  {String(h).padStart(2, "0")}
                </span>
              ))}
          </div>
        </div>
        {rows.length === 0 && <EmptyState title="Keine Ressourcen" hint="Depotfilter anpassen." />}
        {rows.map((r) => (
          <div key={r.id} className="flex border-b border-line/60 last:border-0">
            <div className="sticky left-0 z-30 w-52 shrink-0 bg-surface px-3 py-2">
              <p className="truncate text-xs font-medium text-fg">{r.label}</p>
              <p className="truncate text-[10px] text-fg-subtle">{r.sub}</p>
            </div>
            <div className="relative h-12 flex-1">
              {hours.map((h) => (
                <span
                  key={h}
                  className="absolute inset-y-0 border-l border-line/40"
                  style={{ left: `${((h - FROM_H) / (TO_H - FROM_H)) * 100}%` }}
                  aria-hidden
                />
              ))}
              {r.shift &&
                shiftSegments(r.shift[0], r.shift[1]).map(([from, to]) => (
                  <span
                    key={from}
                    className="absolute inset-y-1 rounded bg-surface-2/80"
                    style={{ left: `${from}%`, width: `${Math.max(0, to - from)}%` }}
                    title={`Schicht ${r.shift?.[0]}–${r.shift?.[1]}`}
                    aria-hidden
                  />
                ))}
              {r.blocked && (
                <span className="absolute inset-1 flex items-center justify-center rounded border border-dashed border-line-strong bg-surface-3/40 text-[11px] text-fg-subtle">
                  {r.blocked}
                </span>
              )}
              {nowPct !== null && (
                <span
                  className="absolute inset-y-0 z-10 w-px bg-bad"
                  style={{ left: `${nowPct}%` }}
                  aria-hidden
                />
              )}
              {r.tours.map((t) => {
                const left = pos(t.planned_start, data.date);
                const end = t.eta_end && t.started ? t.eta_end : t.planned_end;
                const width = Math.max(1.2, pos(end, data.date) - left);
                const tone = barTone(t);
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => onSelect(t.id)}
                    title={`${t.number}: ${fmt.clock(t.planned_start)}–${fmt.clock(end)} · ${t.stops_total} Stopps`}
                    className={`absolute inset-y-2 z-20 flex items-center overflow-hidden rounded-md border px-1.5 text-left text-[10px] font-medium ${tone.bg} ${tone.text} ${
                      selected === t.id
                        ? "ring-2 ring-accent"
                        : "border-transparent hover:ring-1 hover:ring-line-strong"
                    } ${t.stored_status === "draft" ? "border-dashed border-violet" : ""}`}
                    style={{ left: `${left}%`, width: `${width}%` }}
                  >
                    <span className="truncate">
                      {t.number} · {t.stops_total} St.
                      {t.delay_minutes >= 5 && t.started
                        ? ` · +${Math.round(t.delay_minutes)}′`
                        : ""}
                    </span>
                    {t.stops
                      .filter((s) => s.kind === "delivery")
                      .map((s) => (
                        <span
                          key={s.sequence}
                          className={`absolute bottom-0.5 h-1 w-1 rounded-full ${s.state === "done" ? "bg-good" : s.window_state === "late" ? "bg-bad" : "bg-current opacity-60"}`}
                          style={{
                            left: `${((pos(s.planned_arrival, data.date) - left) / width) * 100}%`,
                          }}
                          aria-hidden
                        />
                      ))}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
        <div className="flex flex-wrap gap-3 px-3 py-2 text-[10px] text-fg-subtle">
          <Legend cls={TONE_CLASSES.violet.bg} label="Entwurf" />
          <Legend cls={TONE_CLASSES.accent.bg} label="Freigegeben / unterwegs" />
          <Legend cls={TONE_CLASSES.warn.bg} label="Verspätungsrisiko" />
          <Legend cls={TONE_CLASSES.bad.bg} label="Kritisch" />
          <Legend cls={TONE_CLASSES.good.bg} label="Abgeschlossen" />
          <Legend cls="bg-surface-2" label="Schicht" />
          <span className="flex items-center gap-1">
            <span className="h-3 w-px bg-bad" /> Jetzt
          </span>
        </div>
      </div>
    </div>
  );
}

function Legend({ cls, label }: { cls: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <span className={`h-2.5 w-4 rounded-sm ${cls}`} /> {label}
    </span>
  );
}

function TourPanel({
  tour,
  data,
  onClose,
  onEdit,
  onChanged,
}: {
  tour: TourRow;
  data: DispatchData;
  onClose: () => void;
  onEdit: () => void;
  onChanged: () => void;
}) {
  const { can } = useSession();
  const { busy, run } = useAction();
  const [addId, setAddId] = useState("");
  const running =
    tour.started && !["completed", "cancelled", "aborted"].includes(tour.stored_status);
  const addable = data.orders.filter(
    (o) =>
      o.planning_status === "open" &&
      !o.tour_id &&
      o.depot_id === tour.depot.id &&
      berlinDate(o.delivery_window_start) === data.date,
  );
  const changeOrders = async (add: string[], remove: string[]) => {
    const r = await run(
      "orders",
      () => api("POST", `tours/${tour.id}/orders`, { add, remove, optimize: true }),
      add.length
        ? "Auftrag aufgenommen, Resttour neu berechnet"
        : "Auftrag entfernt, Resttour neu berechnet",
    );
    if (r) {
      setAddId("");
      onChanged();
    }
  };
  return (
    <Drawer
      open
      onClose={onClose}
      title={
        <span className="flex flex-wrap items-center gap-2">
          {tour.number}
          <Pill tone={TOUR_STATUS_TONE[tour.stored_status] ?? "idle"}>
            {statusLabel("tour", tour.stored_status)}
          </Pill>
          {tour.started && (
            <Pill tone={liveTone(tour.state)}>{statusLabel("live", tour.state)}</Pill>
          )}
          {tour.simulated && <SimulatedBadge />}
        </span>
      }
      subtitle={`${tour.depot.name} · ${tour.vehicle?.plate ?? "–"} · ${tour.driver?.name ?? "–"} · v${tour.version}`}
    >
      <div className="flex flex-col gap-4 p-5 text-sm">
        <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          <Kv
            label="Plan"
            value={`${fmt.clock(tour.planned_start)}–${fmt.clock(tour.planned_end)}`}
          />
          <Kv label="ETA Ende" value={fmt.clock(tour.eta_end)} />
          <Kv label="Strecke" value={fmt.km(tour.distance_km)} />
          <Kv
            label="Ladung"
            value={`${tour.load_pallets} Pal. · ${fmt.int(tour.load_weight_kg)} kg`}
          />
          <Kv label="Kosten (Plan)" value={fmt.eur(tour.planned_cost)} />
          <Kv label="Erlös" value={fmt.eur(tour.revenue)} />
          <Kv label="Auslastung" value={fmt.pct(tour.utilization)} />
          <Kv
            label="Erfassung"
            value={tour.execution_mode === "reported" ? "Fahrer-App" : "Simulation"}
          />
        </div>
        {tour.notes && <p className="text-xs text-fg-muted">Hinweis: {tour.notes}</p>}

        <TourActions tour={tour} onChanged={onChanged} />
        {can("dispatch") &&
          !tour.started &&
          ["draft", "released", "assigned"].includes(tour.stored_status) && (
            <Button size="sm" icon={Pencil} onClick={onEdit} className="self-start">
              Ressourcen, Zeit und Aufträge bearbeiten
            </Button>
          )}

        <section>
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
            Stopps
          </h3>
          <ol className="flex flex-col gap-1.5">
            {tour.stops.map((s) => {
              const st =
                s.state === "done"
                  ? STOP_STATUS.done
                  : s.state === "current"
                    ? STOP_STATUS.arrived
                    : STOP_STATUS.open;
              return (
                <li key={s.sequence} className="flex items-start gap-2 text-xs">
                  <span className="w-10 shrink-0 text-fg-subtle tabular-nums">
                    {fmt.clock(s.arrival ?? s.planned_arrival)}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="text-fg">
                      {s.kind === "delivery"
                        ? `${s.order_number} · ${s.customer ?? s.name}`
                        : s.name}
                    </span>
                    <span className="block text-fg-subtle">
                      {s.city}
                      {s.window_end &&
                        ` · Fenster ${fmt.clock(s.window_start)}–${fmt.clock(s.window_end)}`}
                    </span>
                  </span>
                  {s.kind === "delivery" && (
                    <Pill tone={s.window_state === "late" ? "bad" : st.tone} dot={false}>
                      {s.window_state === "late" && s.state !== "done" ? "Verspätet" : st.label}
                    </Pill>
                  )}
                  {can("dispatch") &&
                    running &&
                    s.kind === "delivery" &&
                    s.state === "open" &&
                    s.order_id && (
                      <button
                        type="button"
                        aria-label={`${s.order_number} aus der Tour nehmen`}
                        title="Aus der laufenden Tour nehmen"
                        disabled={busy !== null}
                        onClick={() => changeOrders([], [s.order_id!])}
                        className="rounded p-1 text-fg-subtle hover:bg-surface-2 hover:text-bad-text"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden />
                      </button>
                    )}
                </li>
              );
            })}
          </ol>
        </section>

        {can("dispatch") && running && (
          <section className="flex flex-col gap-2 rounded-xl border border-line p-3">
            <p className="text-xs font-medium text-fg">Auftrag in laufende Tour aufnehmen</p>
            <div className="flex gap-2">
              <Select
                aria-label="Offener Auftrag"
                value={addId}
                placeholder={
                  addable.length ? "Offenen Auftrag wählen …" : "keine passenden offenen Aufträge"
                }
                onChange={(e) => setAddId(e.target.value)}
                options={addable.map((o) => ({
                  value: o.id,
                  label: `${o.number} · ${o.delivery_city} · ${fmt.clock(o.delivery_window_start)}–${fmt.clock(o.delivery_window_end)}`,
                }))}
              />
              <Button
                size="md"
                disabled={!addId}
                busy={busy === "orders"}
                onClick={() => changeOrders([addId], [])}
              >
                Aufnehmen
              </Button>
            </div>
            <p className="text-[11px] text-fg-subtle">
              Die Resttour wird ab der aktuellen Position neu berechnet; erledigte Stopps bleiben
              unverändert. Der Fahrer sieht die Änderung in der Fahrer-App.
            </p>
          </section>
        )}
      </div>
    </Drawer>
  );
}

function Kv({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-surface-2/60 px-2.5 py-1.5">
      <p className="text-[10px] text-fg-subtle">{label}</p>
      <p className="font-medium text-fg tabular-nums">{value}</p>
    </div>
  );
}

/** Disposition: Gantt je Fahrzeug/Fahrer, Tourbildung, automatische Planung. */
export function DispatchModule() {
  const params = useSearchParams();
  const router = useRouter();
  const { overview, refresh } = useTms();
  const { can } = useSession();
  const toast = useToast();
  const { busy, run } = useAction();
  const today = overview?.meta.day ?? "";
  const date = params.get("date") ?? today;
  const selected = params.get("tour");
  const [mode, setMode] = useState<"vehicle" | "driver">("vehicle");
  const [depot, setDepot] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [builder, setBuilder] = useState<null | { tour: TourRow | null; orders: string[] }>(null);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const dispatch = useResource<DispatchData>(date ? `dispatch?date=${date}` : null, 30_000);
  const data = dispatch.data;

  const setParams = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k);
      else next.set(k, v);
    }
    router.replace(`/disposition?${next.toString()}`, { scroll: false });
  };
  const reload = () => {
    dispatch.reload();
    refresh();
  };

  const openOrders = useMemo(
    () =>
      (data?.orders ?? []).filter(
        (o) =>
          ["new", "open"].includes(o.planning_status) &&
          !o.tour_id &&
          berlinDate(o.delivery_window_start) === date &&
          (!depot || o.depot_id === depot),
      ),
    [data, date, depot],
  );
  const tour = data?.tours.find((t) => t.id === selected) ?? null;
  const pickedOrders = openOrders.filter((o) => picked.includes(o.id));
  const pickedDepots = new Set(pickedOrders.map((o) => o.depot_id));

  const autoPlan = async (depotId: string) => {
    const r = await run("auto", () =>
      api<{ proposal: Proposal }>("POST", "dispatch/auto-plan", {
        day: date,
        depot_id: depotId,
        order_ids: picked.length ? picked : null,
      }),
    );
    if (r) setProposal(r.proposal);
  };

  return (
    <>
      <PageHeader
        title="Disposition"
        description="Zeitleiste je Fahrzeug bzw. Fahrer, Tourbildung mit Restriktionsprüfung und automatische Tagesplanung"
        actions={
          <>
            <Button
              icon={ChevronLeft}
              aria-label="Vortag"
              onClick={() => setParams({ date: addDays(date, -1), tour: null })}
            />
            <Input
              type="date"
              aria-label="Tag"
              value={date}
              onChange={(e) => e.target.value && setParams({ date: e.target.value, tour: null })}
              className="w-40"
            />
            <Button
              icon={ChevronRight}
              aria-label="Folgetag"
              onClick={() => setParams({ date: addDays(date, 1), tour: null })}
            />
            {date !== today && (
              <Button variant="ghost" onClick={() => setParams({ date: today, tour: null })}>
                Heute
              </Button>
            )}
          </>
        }
      />
      <div className="grid gap-4 px-4 pb-8 sm:px-6 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Card
          title={date ? dayLabel(date) : "Zeitleiste"}
          icon={CalendarRange}
          subtitle={
            data
              ? `${data.tours.filter((t) => t.stored_status !== "cancelled").length} Touren`
              : undefined
          }
          actions={
            <>
              {data?.meta.simulated && <SimulatedBadge />}
              <Select
                aria-label="Depot"
                value={depot}
                placeholder="Alle Depots"
                onChange={(e) => setDepot(e.target.value)}
                options={(data?.depots ?? []).map((d) => ({ value: d.id, label: d.name }))}
                className="w-40"
              />
              <Segmented
                label="Ansicht"
                value={mode}
                onChange={setMode}
                options={[
                  { value: "vehicle", label: "Fahrzeuge" },
                  { value: "driver", label: "Fahrer" },
                ]}
              />
            </>
          }
          bodyClassName="p-0"
        >
          {dispatch.error ? (
            <ErrorState message={dispatch.error} onRetry={dispatch.reload} />
          ) : !data || !overview ? (
            <div className="flex flex-col gap-2 p-4">
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <Skeleton key={i} className="h-10" />
              ))}
            </div>
          ) : (
            <Gantt
              data={data}
              mode={mode}
              depot={depot}
              selected={selected}
              nowIso={overview.meta.now}
              onSelect={(id) => setParams({ tour: id })}
            />
          )}
        </Card>

        <Card
          title="Offene Aufträge"
          icon={ListChecks}
          subtitle={`${openOrders.length} für diesen Tag`}
          bodyClassName="p-0 flex flex-col"
        >
          {can("dispatch") && (
            <div className="flex flex-wrap gap-2 border-b border-line px-3 py-2.5">
              <Button
                size="sm"
                variant="primary"
                icon={Plus}
                disabled={!data || pickedDepots.size > 1}
                title={
                  pickedDepots.size > 1 ? "Aufträge verschiedener Depots ausgewählt" : undefined
                }
                onClick={() =>
                  setBuilder({
                    tour: null,
                    orders: picked.filter(
                      (id) => openOrders.find((o) => o.id === id)?.planning_status === "open",
                    ),
                  })
                }
              >
                Tour bilden{picked.length ? ` (${picked.length})` : ""}
              </Button>
              {(data?.depots ?? [])
                .filter((d) => d.active && (!depot || d.id === depot))
                .map((d) => (
                  <Button
                    key={d.id}
                    size="sm"
                    icon={Wand2}
                    busy={busy === "auto"}
                    disabled={
                      !openOrders.some((o) => o.depot_id === d.id && o.planning_status === "open")
                    }
                    onClick={() => autoPlan(d.id)}
                    title="Automatische Tourenbildung (VRP) als Vorschlag"
                  >
                    Auto-Planung {d.name.replace(/^Depot\s*/i, "")}
                  </Button>
                ))}
            </div>
          )}
          {!data ? (
            <Skeleton className="m-3 h-40" />
          ) : openOrders.length === 0 ? (
            <EmptyState
              title="Keine offenen Aufträge"
              hint="Alle Aufträge dieses Tages sind disponiert."
            />
          ) : (
            <ul className="max-h-[560px] overflow-y-auto">
              {openOrders.map((o) => (
                <li key={o.id} className="border-b border-line/60 px-3 py-2 last:border-0">
                  <div className="flex items-start gap-2">
                    {can("dispatch") && (
                      <input
                        type="checkbox"
                        aria-label={`${o.number} auswählen`}
                        disabled={o.planning_status !== "open"}
                        checked={picked.includes(o.id)}
                        onChange={(e) =>
                          setPicked((ids) =>
                            e.target.checked ? [...ids, o.id] : ids.filter((x) => x !== o.id),
                          )
                        }
                        className="mt-0.5 h-4 w-4"
                      />
                    )}
                    <div className="min-w-0 flex-1 text-xs">
                      <p className="flex flex-wrap items-center gap-1.5">
                        <span className="font-medium text-fg">{o.number}</span>
                        {o.priority !== "normal" && (
                          <Pill tone={PRIORITY[o.priority].tone} dot={false}>
                            {PRIORITY[o.priority].label}
                          </Pill>
                        )}
                        {o.planning_status === "new" && (
                          <Pill tone="violet" dot={false}>
                            Neu – erst freigeben
                          </Pill>
                        )}
                      </p>
                      <p className="text-fg-muted">
                        {o.delivery_city} · {o.customer}
                      </p>
                      <p className="text-fg-subtle tabular-nums">
                        {fmt.clock(o.delivery_window_start)}–{fmt.clock(o.delivery_window_end)} ·{" "}
                        {o.pallets} Pal. · {fmt.int(o.weight_kg)} kg ·{" "}
                        {data.depots.find((d) => d.id === o.depot_id)?.name ?? "–"}
                      </p>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {picked.length > 0 && (
            <div className="mt-auto flex items-center justify-between border-t border-line px-3 py-2 text-xs text-fg-subtle">
              {pickedOrders.reduce((s, o) => s + o.pallets, 0)} Pal. ausgewählt
              <Button size="sm" variant="ghost" onClick={() => setPicked([])}>
                Auswahl aufheben
              </Button>
            </div>
          )}
        </Card>
      </div>

      {tour && data && (
        <TourPanel
          key={tour.id}
          tour={tour}
          data={data}
          onClose={() => setParams({ tour: null })}
          onEdit={() =>
            setBuilder({
              tour,
              orders: tour.stops.filter((s) => s.order_id).map((s) => s.order_id!),
            })
          }
          onChanged={reload}
        />
      )}
      {builder && data && (
        <TourBuilder
          data={data}
          tour={builder.tour}
          initialOrders={builder.orders}
          onClose={() => setBuilder(null)}
          onSaved={(id, warnings) => {
            setBuilder(null);
            setPicked([]);
            if (warnings.length) toast("good", `Hinweise: ${warnings.join("; ")}`);
            reload();
            setParams({ tour: id });
          }}
        />
      )}
      <Dialog
        open={proposal !== null}
        onClose={() => setProposal(null)}
        title={proposal?.title ?? ""}
        width="max-w-3xl"
      >
        {proposal && (
          <ProposalView
            proposal={proposal}
            onDecided={(p) => {
              setProposal(p);
              setPicked([]);
              reload();
            }}
          />
        )}
      </Dialog>
    </>
  );
}
