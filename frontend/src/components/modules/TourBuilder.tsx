"use client";

import { AlertTriangle, Calculator, CheckCircle2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Button, Checkbox, Field, FormGrid, Input, Select, Textarea } from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { Pill } from "@/components/ui/Pill";
import { api } from "@/lib/tms/api";
import { fmt } from "@/lib/tms/format";
import { useAction } from "@/lib/tms/hooks";
import { berlinDate, berlinIso, berlinTime } from "@/lib/tms/labels";
import type { DispatchData, TourRow } from "@/lib/tms/types";

interface Preview {
  ok: boolean;
  errors: string[];
  warnings: string[];
  plan: {
    start: string;
    end: string;
    distance_km: number;
    drive_minutes: number;
    cost: {
      total_eur: number;
      fuel_eur: number;
      labor_eur: number;
      toll_eur: number;
      vehicle_eur: number;
    };
    reference_distance_km: number;
    reference_cost: number;
    window_violations: number;
    breaks: { start: string; minutes: number }[];
    stops: {
      sequence: number;
      kind: string;
      order_number: string | null;
      name: string;
      city: string;
      arrival: string;
      departure: string;
      window_start: string | null;
      window_end: string | null;
      late: boolean;
      distance_km: number;
    }[];
  } | null;
}

/**
 * Tourbildung bzw. Bearbeitung einer noch nicht gestarteten Tour: Ressourcenwahl,
 * Restriktionsprüfung (Vorschau) und Anlage als Entwurf.
 */
/**
 * Vorschlag für die Abfahrt: 07:00 Uhr bzw. am aktuellen Tag die nächste Viertelstunde
 * mindestens 10 min nach der Systemzeit (Demo: Simulationsuhr).
 */
function defaultStart(day: string, nowIso: string): string {
  if (berlinDate(nowIso) !== day) return "07:00";
  const [h, m] = berlinTime(nowIso).split(":").map(Number);
  const minutes = Math.ceil((h * 60 + m + 10) / 15) * 15;
  if (minutes < 7 * 60) return "07:00";
  if (minutes >= 24 * 60) return "23:45";
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

export function TourBuilder({
  data,
  tour,
  initialOrders,
  onClose,
  onSaved,
}: {
  data: DispatchData;
  tour: TourRow | null;
  initialOrders: string[];
  onClose: () => void;
  onSaved: (tourId: string, warnings: string[]) => void;
}) {
  const ordersById = useMemo(() => new Map(data.orders.map((o) => [o.id, o])), [data.orders]);
  const firstOrder = ordersById.get(initialOrders[0] ?? "");
  const [depotId, setDepotId] = useState(
    tour?.depot.id ?? firstOrder?.depot_id ?? data.depots[0]?.id ?? "",
  );
  const [vehicleId, setVehicleId] = useState(tour?.vehicle?.id ?? "");
  const [driverId, setDriverId] = useState(tour?.driver?.id ?? "");
  const [start, setStart] = useState(
    tour ? berlinTime(tour.planned_start) : defaultStart(data.date, data.meta.now),
  );
  const [orderIds, setOrderIds] = useState<string[]>(initialOrders);
  const [optimize, setOptimize] = useState(true);
  const [notes, setNotes] = useState(tour?.notes ?? "");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const { busy, run } = useAction();
  const seq = useRef(0);

  const candidates = data.orders.filter(
    (o) =>
      o.depot_id === depotId &&
      berlinDate(o.delivery_window_start) === data.date &&
      ((o.planning_status === "open" && !o.tour_id) || (tour && o.tour_id === tour.id)),
  );
  const vehicles = data.vehicles.filter((v) => v.active);
  const drivers = data.drivers.filter((d) => d.active);
  const selectedOrders = orderIds.map((id) => ordersById.get(id)).filter((o) => o !== undefined);
  const pallets = selectedOrders.reduce((sum, o) => sum + o.pallets, 0);
  const weight = selectedOrders.reduce((sum, o) => sum + o.weight_kg, 0);
  const vehicle = data.vehicles.find((v) => v.id === vehicleId);

  const body = useMemo(
    () => ({
      depot_id: depotId,
      vehicle_id: vehicleId,
      driver_id: driverId,
      start: berlinIso(data.date, start || "07:00"),
      order_ids: orderIds,
      optimize,
      notes: notes || null,
    }),
    [depotId, vehicleId, driverId, start, orderIds, optimize, notes, data.date],
  );
  const complete = Boolean(
    depotId && vehicleId && driverId && orderIds.length && /^\d\d:\d\d$/.test(start),
  );

  useEffect(() => {
    if (!complete) return;
    const id = ++seq.current;
    const timer = window.setTimeout(() => {
      setPreviewing(true);
      const path = tour ? `tours/preview?tour_id=${encodeURIComponent(tour.id)}` : "tours/preview";
      api<Preview>("POST", path, body)
        .then((p) => {
          if (seq.current === id) setPreview(p);
        })
        .catch((e: unknown) => {
          if (seq.current === id)
            setPreview({
              ok: false,
              errors: [e instanceof Error ? e.message : String(e)],
              warnings: [],
              plan: null,
            });
        })
        .finally(() => {
          if (seq.current === id) setPreviewing(false);
        });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [body, complete, tour]);

  const save = async () => {
    const res = await run(
      "save",
      () =>
        tour
          ? api<{ tour: TourRow; warnings: string[] }>("PATCH", `tours/${tour.id}`, {
              vehicle_id: vehicleId,
              driver_id: driverId,
              start: body.start,
              order_ids: orderIds,
              optimize,
              notes: notes || null,
            })
          : api<{ tour: TourRow; warnings: string[] }>("POST", "tours", body),
      (r) =>
        tour ? `Tour ${r.tour.number} gespeichert` : `Tour ${r.tour.number} als Entwurf angelegt`,
    );
    if (res) onSaved(res.tour.id, res.warnings);
  };

  const p = preview && complete ? preview : null;

  return (
    <Dialog
      open
      onClose={onClose}
      title={tour ? `Tour ${tour.number} bearbeiten` : "Neue Tour bilden"}
      width="max-w-5xl"
      footer={
        <>
          <span className="mr-auto text-[11px] text-fg-subtle">
            Neue Touren entstehen als Entwurf und werden erst mit „Freigeben“ an den Fahrer
            übermittelt.
          </span>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button variant="primary" busy={busy === "save"} disabled={!p?.ok} onClick={save}>
            {tour ? "Änderungen speichern" : "Als Entwurf anlegen"}
          </Button>
        </>
      }
    >
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <div className="flex flex-col gap-4">
          <FormGrid>
            <Field label="Depot" required>
              {(id) => (
                <Select
                  id={id}
                  value={depotId}
                  disabled={Boolean(tour)}
                  onChange={(e) => {
                    setDepotId(e.target.value);
                    setOrderIds([]);
                  }}
                  options={data.depots.map((d) => ({
                    value: d.id,
                    label: `${d.name} (${d.opening_from}–${d.opening_to})`,
                  }))}
                />
              )}
            </Field>
            <Field
              label="Abfahrt Depot"
              required
              hint={
                berlinDate(data.meta.now) === data.date
                  ? `${data.meta.simulated ? "Simulationsuhr" : "Uhrzeit"} jetzt: ${berlinTime(data.meta.now)} – Abfahrt muss danach liegen`
                  : undefined
              }
            >
              {(id) => (
                <Input
                  id={id}
                  type="time"
                  value={start}
                  onChange={(e) => setStart(e.target.value)}
                />
              )}
            </Field>
            <Field
              label="Fahrzeug"
              required
              hint={
                vehicle
                  ? `${vehicle.pallets} Pal. · ${fmt.int(vehicle.payload_kg)} kg · Klasse ${vehicle.license_class}`
                  : undefined
              }
            >
              {(id) => (
                <Select
                  id={id}
                  value={vehicleId}
                  placeholder="Fahrzeug wählen …"
                  onChange={(e) => {
                    setVehicleId(e.target.value);
                    const v = data.vehicles.find((x) => x.id === e.target.value);
                    if (v?.driver_id && !driverId) setDriverId(v.driver_id);
                  }}
                  options={vehicles.map((v) => ({
                    value: v.id,
                    label: `${v.plate} · ${v.type}${v.depot_id !== depotId ? " (anderes Depot)" : ""}${
                      v.availability === "maintenance"
                        ? " – Wartung"
                        : v.availability === "breakdown"
                          ? " – Ausfall"
                          : ""
                    }`,
                    disabled: v.availability === "maintenance" || v.availability === "breakdown",
                  }))}
                />
              )}
            </Field>
            <Field label="Fahrer" required>
              {(id) => (
                <Select
                  id={id}
                  value={driverId}
                  placeholder="Fahrer wählen …"
                  onChange={(e) => setDriverId(e.target.value)}
                  options={drivers.map((d) => ({
                    value: d.id,
                    label: `${d.name} · ${d.license_classes.join("/")} · ${d.shift_start}–${d.shift_end}${
                      d.absence
                        ? ` – abwesend (${d.absence})`
                        : d.status === "unavailable"
                          ? " – nicht verfügbar"
                          : ""
                    }`,
                    disabled: Boolean(d.absence),
                  }))}
                />
              )}
            </Field>
          </FormGrid>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <p className="text-xs font-medium text-fg-muted">
                Aufträge ({orderIds.length}) · {pallets} Pal. · {fmt.int(weight)} kg
              </p>
              {vehicle && (pallets > vehicle.pallets || weight > vehicle.payload_kg) && (
                <Pill tone="bad" dot={false}>
                  Kapazität überschritten
                </Pill>
              )}
            </div>
            <ul className="flex max-h-72 flex-col overflow-y-auto rounded-lg border border-line">
              {candidates.length === 0 && (
                <li className="px-3 py-4 text-center text-xs text-fg-subtle">
                  Keine offenen Aufträge für dieses Depot und diesen Tag.
                </li>
              )}
              {candidates.map((o) => (
                <li key={o.id} className="border-b border-line/70 px-3 py-1.5 last:border-0">
                  <Checkbox
                    checked={orderIds.includes(o.id)}
                    onChange={(on) =>
                      setOrderIds((ids) => (on ? [...ids, o.id] : ids.filter((x) => x !== o.id)))
                    }
                    label={
                      <span className="text-xs">
                        <span className="font-medium text-fg">{o.number}</span>{" "}
                        <span className="text-fg-muted">
                          {o.delivery_city} · {o.customer} · {fmt.clock(o.delivery_window_start)}–
                          {fmt.clock(o.delivery_window_end)} · {o.pallets} Pal.
                        </span>
                      </span>
                    }
                  />
                </li>
              ))}
            </ul>
          </div>
          <Checkbox
            label="Reihenfolge optimieren (OR-Tools, Zeitfenster berücksichtigt)"
            checked={optimize}
            onChange={setOptimize}
          />
          <Field label="Hinweise zur Tour">
            {(id) => (
              <Textarea
                id={id}
                rows={2}
                value={notes}
                maxLength={1000}
                onChange={(e) => setNotes(e.target.value)}
              />
            )}
          </Field>
        </div>

        <div className="flex min-w-0 flex-col gap-3">
          <p className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
            <Calculator className="h-3.5 w-3.5" aria-hidden /> Vorschau und Prüfung
            {previewing && <span className="font-normal normal-case">· wird berechnet …</span>}
          </p>
          {!complete ? (
            <p className="rounded-lg border border-dashed border-line-strong px-3 py-6 text-center text-xs text-fg-subtle">
              Depot, Fahrzeug, Fahrer, Abfahrt und mindestens einen Auftrag wählen.
            </p>
          ) : !p ? (
            <p className="px-3 py-6 text-center text-xs text-fg-subtle">
              Vorschau wird berechnet …
            </p>
          ) : (
            <>
              {p.errors.length > 0 && (
                <ul className="rounded-lg border border-bad/40 bg-bad-soft px-3 py-2 text-xs text-bad-text">
                  {p.errors.map((e) => (
                    <li key={e} className="flex gap-1.5">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden /> {e}
                    </li>
                  ))}
                </ul>
              )}
              {p.warnings.length > 0 && (
                <ul className="rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-xs text-warn-text">
                  {p.warnings.map((w) => (
                    <li key={w}>• {w}</li>
                  ))}
                </ul>
              )}
              {p.ok && (
                <p className="flex items-center gap-1.5 text-xs text-good-text">
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden /> Alle harten Restriktionen
                  erfüllt
                </p>
              )}
              {p.plan && (
                <>
                  <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                    <Kv
                      label="Zeitraum"
                      value={`${fmt.clock(p.plan.start)}–${fmt.clock(p.plan.end)}`}
                    />
                    <Kv label="Strecke" value={fmt.km(p.plan.distance_km)} />
                    <Kv label="Lenkzeit" value={fmt.minutes(p.plan.drive_minutes)} />
                    <Kv label="Kosten" value={fmt.eurExact(p.plan.cost.total_eur)} />
                  </div>
                  <ol className="flex flex-col gap-1 text-xs">
                    {p.plan.stops.map((s) => (
                      <li key={s.sequence} className="flex gap-2 tabular-nums">
                        <span className="w-10 shrink-0 text-fg-subtle">{fmt.clock(s.arrival)}</span>
                        <span className="min-w-0 flex-1 truncate text-fg">
                          {s.kind === "delivery"
                            ? `${s.order_number} · ${s.name}, ${s.city}`
                            : s.name}
                        </span>
                        {s.window_end && (
                          <span className={s.late ? "text-bad-text" : "text-fg-subtle"}>
                            bis {fmt.clock(s.window_end)}
                          </span>
                        )}
                      </li>
                    ))}
                  </ol>
                  {p.plan.breaks.length > 0 && (
                    <p className="text-[11px] text-fg-subtle">
                      Lenkzeitunterbrechungen:{" "}
                      {p.plan.breaks
                        .map((b) => `${fmt.clock(b.start)} (${b.minutes} min)`)
                        .join(", ")}
                    </p>
                  )}
                  <p className="text-[11px] text-fg-subtle">
                    Referenz (Eingangsreihenfolge): {fmt.km(p.plan.reference_distance_km)} ·{" "}
                    {fmt.eurExact(p.plan.reference_cost)}. Fahrzeiten geschätzt (Luftlinie ×
                    Umwegfaktor, keine kostenpflichtigen Routing-Abfragen).
                  </p>
                </>
              )}
            </>
          )}
        </div>
      </div>
    </Dialog>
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
