"use client";

import { Pencil, Plus, Trash2, Truck, Wrench } from "lucide-react";
import { useState } from "react";

import { PageHeader } from "@/components/shell/AppShell";
import { Card } from "@/components/ui/Card";
import {
  Button,
  Checkbox,
  ConfirmDialog,
  DataTable,
  Field,
  FilterChips,
  FormGrid,
  Input,
  Select,
  Textarea,
} from "@/components/ui/Form";
import { Dialog, Drawer } from "@/components/ui/Overlay";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource } from "@/lib/tms/hooks";
import { AVAILABILITY } from "@/lib/tms/labels";
import { useSession } from "@/lib/tms/session";
import type { DepotFull, DriverRow, Meta, VehicleRow, VehicleType } from "@/lib/tms/types";

interface VehicleForm {
  plate: string;
  type_code: string;
  depot_id: string;
  odometer_km: string;
  maintenance_due_km: string;
  maintenance_due_date: string;
  availability: "available" | "maintenance" | "breakdown";
  driver_id: string;
  telematics: string;
  active: boolean;
  notes: string;
}

function VehicleDialog({
  vehicle,
  types,
  depots,
  drivers,
  onClose,
  onSaved,
}: {
  vehicle: VehicleRow | null;
  types: VehicleType[];
  depots: DepotFull[];
  drivers: DriverRow[];
  onClose: () => void;
  onSaved: (id: string) => void;
}) {
  const [f, setF] = useState<VehicleForm>(() => ({
    plate: vehicle?.plate ?? "",
    type_code: vehicle?.type_code ?? types[0]?.code ?? "",
    depot_id: vehicle?.depot_id ?? depots[0]?.id ?? "",
    odometer_km: String(vehicle?.odometer_km ?? 0),
    maintenance_due_km: String(vehicle?.maintenance_due_km ?? 60000),
    maintenance_due_date: vehicle?.maintenance_due_date ?? "",
    availability: (vehicle && vehicle.stored_availability !== "in_use"
      ? vehicle.stored_availability
      : "available") as VehicleForm["availability"],
    driver_id: vehicle?.driver_id ?? "",
    telematics: vehicle?.telematics ?? "keine",
    active: vehicle?.active ?? true,
    notes: vehicle?.notes ?? "",
  }));
  const { busy, run } = useAction();
  const set = (p: Partial<VehicleForm>) => setF((x) => ({ ...x, ...p }));
  const type = types.find((t) => t.code === f.type_code);
  const save = async () => {
    const body = {
      ...f,
      odometer_km: Number(f.odometer_km) || 0,
      maintenance_due_km: Number(f.maintenance_due_km) || 0,
      maintenance_due_date: f.maintenance_due_date || null,
      driver_id: f.driver_id || null,
      notes: f.notes || null,
    };
    const r = await run(
      "save",
      () =>
        vehicle
          ? api<{ vehicle: { id: string } }>("PUT", `vehicles/${vehicle.id}`, body)
          : api<{ vehicle: { id: string } }>("POST", "vehicles", body),
      vehicle ? "Fahrzeug gespeichert" : "Fahrzeug angelegt",
    );
    if (r) onSaved(r.vehicle.id);
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={vehicle ? `${vehicle.plate} bearbeiten` : "Neues Fahrzeug"}
      width="max-w-2xl"
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "save"}
            disabled={f.plate.trim().length < 3}
            onClick={save}
          >
            Speichern
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <FormGrid>
          <Field label="Kennzeichen" required>
            {(id) => (
              <Input
                id={id}
                value={f.plate}
                maxLength={16}
                placeholder="F-TM 1234"
                onChange={(e) => set({ plate: e.target.value })}
              />
            )}
          </Field>
          <Field
            label="Fahrzeugtyp"
            required
            hint={
              type
                ? `${type.pallets} Pal. · ${fmt.int(type.payload_kg)} kg · Klasse ${type.license_class} · ${type.consumption_l_per_100km} l/100 km`
                : undefined
            }
          >
            {(id) => (
              <Select
                id={id}
                value={f.type_code}
                onChange={(e) => set({ type_code: e.target.value })}
                options={types.map((t) => ({ value: t.code, label: t.label }))}
              />
            )}
          </Field>
          <Field label="Standortdepot" required>
            {(id) => (
              <Select
                id={id}
                value={f.depot_id}
                onChange={(e) => set({ depot_id: e.target.value })}
                options={depots.map((d) => ({ value: d.id, label: d.name }))}
              />
            )}
          </Field>
          <Field label="Verfügbarkeit">
            {(id) => (
              <Select
                id={id}
                value={f.availability}
                onChange={(e) =>
                  set({ availability: e.target.value as VehicleForm["availability"] })
                }
                options={[
                  { value: "available", label: "Verfügbar" },
                  { value: "maintenance", label: "In Wartung" },
                  { value: "breakdown", label: "Ausgefallen" },
                ]}
              />
            )}
          </Field>
          <Field label="Kilometerstand">
            {(id) => (
              <Input
                id={id}
                type="number"
                min={0}
                value={f.odometer_km}
                onChange={(e) => set({ odometer_km: e.target.value })}
              />
            )}
          </Field>
          <Field label="Nächste Wartung bei km">
            {(id) => (
              <Input
                id={id}
                type="number"
                min={0}
                value={f.maintenance_due_km}
                onChange={(e) => set({ maintenance_due_km: e.target.value })}
              />
            )}
          </Field>
          <Field label="Nächste Wartung/HU am">
            {(id) => (
              <Input
                id={id}
                type="date"
                value={f.maintenance_due_date}
                onChange={(e) => set({ maintenance_due_date: e.target.value })}
              />
            )}
          </Field>
          <Field label="Stammfahrer">
            {(id) => (
              <Select
                id={id}
                value={f.driver_id}
                placeholder="keiner"
                onChange={(e) => set({ driver_id: e.target.value })}
                options={drivers
                  .filter((d) => d.active)
                  .map((d) => ({
                    value: d.id,
                    label: `${d.name} (${d.license_classes.join("/")})`,
                  }))}
              />
            )}
          </Field>
          <Field label="Telematik" hint="Anbindung externer Telematik ist nicht umgesetzt">
            {(id) => (
              <Input
                id={id}
                value={f.telematics}
                maxLength={40}
                onChange={(e) => set({ telematics: e.target.value })}
              />
            )}
          </Field>
        </FormGrid>
        <Field label="Notizen">
          {(id) => (
            <Textarea
              id={id}
              rows={2}
              value={f.notes}
              maxLength={1000}
              onChange={(e) => set({ notes: e.target.value })}
            />
          )}
        </Field>
        <Checkbox
          label="Aktiv (für die Disposition verfügbar)"
          checked={f.active}
          onChange={(active) => set({ active })}
        />
      </div>
    </Dialog>
  );
}

function MaintenanceDialog({
  vehicle,
  today,
  onClose,
  onSaved,
}: {
  vehicle: VehicleRow;
  today: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [f, setF] = useState({
    day: today,
    kind: "Inspektion",
    odometer_km: String(vehicle.odometer_km),
    note: "",
    cost_eur: "",
    next_due_km: "",
    next_due_date: "",
    release_vehicle:
      vehicle.stored_availability === "maintenance" || vehicle.stored_availability === "breakdown",
  });
  const { busy, run } = useAction();
  const set = (p: Partial<typeof f>) => setF((x) => ({ ...x, ...p }));
  const n = (v: string) => (v.trim() === "" ? null : Number(v));
  return (
    <Dialog
      open
      onClose={onClose}
      title={`Wartung erfassen – ${vehicle.plate}`}
      width="max-w-xl"
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "m"}
            onClick={async () => {
              const r = await run(
                "m",
                () =>
                  api("POST", `vehicles/${vehicle.id}/maintenance`, {
                    day: f.day,
                    kind: f.kind,
                    odometer_km: n(f.odometer_km),
                    note: f.note || null,
                    cost_eur: n(f.cost_eur),
                    next_due_km: n(f.next_due_km),
                    next_due_date: f.next_due_date || null,
                    release_vehicle: f.release_vehicle,
                  }),
                "Wartung erfasst",
              );
              if (r) onSaved();
            }}
          >
            Erfassen
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <FormGrid>
          <Field label="Datum" required>
            {(id) => (
              <Input
                id={id}
                type="date"
                value={f.day}
                onChange={(e) => set({ day: e.target.value })}
              />
            )}
          </Field>
          <Field label="Art" required>
            {(id) => (
              <Select
                id={id}
                value={f.kind}
                onChange={(e) => set({ kind: e.target.value })}
                options={["Inspektion", "Reparatur", "Reifen", "HU/AU", "Sonstiges"].map((x) => ({
                  value: x,
                  label: x,
                }))}
              />
            )}
          </Field>
          <Field label="Kilometerstand">
            {(id) => (
              <Input
                id={id}
                type="number"
                min={0}
                value={f.odometer_km}
                onChange={(e) => set({ odometer_km: e.target.value })}
              />
            )}
          </Field>
          <Field label="Kosten (€)">
            {(id) => (
              <Input
                id={id}
                type="number"
                min={0}
                step="0.01"
                value={f.cost_eur}
                onChange={(e) => set({ cost_eur: e.target.value })}
              />
            )}
          </Field>
          <Field label="Nächste Wartung bei km">
            {(id) => (
              <Input
                id={id}
                type="number"
                min={0}
                value={f.next_due_km}
                onChange={(e) => set({ next_due_km: e.target.value })}
              />
            )}
          </Field>
          <Field label="Nächste Wartung am">
            {(id) => (
              <Input
                id={id}
                type="date"
                value={f.next_due_date}
                onChange={(e) => set({ next_due_date: e.target.value })}
              />
            )}
          </Field>
        </FormGrid>
        <Field label="Bemerkung">
          {(id) => (
            <Input
              id={id}
              value={f.note}
              maxLength={500}
              onChange={(e) => set({ note: e.target.value })}
            />
          )}
        </Field>
        <Checkbox
          label="Fahrzeug danach wieder als verfügbar melden"
          checked={f.release_vehicle}
          onChange={(release_vehicle) => set({ release_vehicle })}
        />
      </div>
    </Dialog>
  );
}

/** Fuhrpark: Fahrzeuge, Kapazitäten, Verfügbarkeit und Wartung. */
export function FleetModule() {
  const { can } = useSession();
  const { refresh } = useTms();
  const res = useResource<{ meta: Meta; vehicles: VehicleRow[]; vehicle_types: VehicleType[] }>(
    "vehicles",
    30_000,
  );
  const depots = useResource<{ depots: DepotFull[] }>("depots");
  const drivers = useResource<{ drivers: DriverRow[] }>("drivers");
  const [filter, setFilter] = useState<
    "all" | "available" | "in_use" | "maintenance" | "breakdown" | "inactive"
  >("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<VehicleRow | "new" | null>(null);
  const [maint, setMaint] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const { busy, run } = useAction();
  const list = res.data?.vehicles ?? [];
  const meta = res.data?.meta;
  const rows = list.filter((v) =>
    filter === "all"
      ? v.active
      : filter === "inactive"
        ? !v.active
        : v.active && v.availability === filter,
  );
  const current = list.find((v) => v.id === selected) ?? null;
  const depotName = (id: string) => depots.data?.depots.find((d) => d.id === id)?.name ?? id;
  const driverName = (id: string | null) =>
    drivers.data?.drivers.find((d) => d.id === id)?.name ?? "–";
  const reload = () => {
    res.reload();
    refresh();
  };
  const count = (k: string) => list.filter((v) => v.active && v.availability === k).length;

  return (
    <>
      <PageHeader
        title="Fuhrpark"
        description="Fahrzeuge, Kapazitäten, Verfügbarkeit und Wartungsplanung"
        actions={
          can("masterdata") && (
            <Button
              variant="primary"
              icon={Plus}
              disabled={!res.data || !depots.data || !drivers.data}
              onClick={() => setEditing("new")}
            >
              Neues Fahrzeug
            </Button>
          )
        }
      />
      <div className="px-4 pb-8 sm:px-6">
        <Card
          title="Fahrzeuge"
          icon={Truck}
          subtitle={meta ? `${rows.length} Fahrzeuge · Stand ${fmt.clock(meta.now)}` : undefined}
          actions={meta?.simulated ? <SimulatedBadge /> : null}
          bodyClassName="p-0"
        >
          <div className="border-b border-line px-4 py-3">
            <FilterChips
              value={filter}
              onChange={setFilter}
              options={[
                { value: "all", label: "Alle aktiven", count: list.filter((v) => v.active).length },
                { value: "available", label: "Verfügbar", count: count("available") },
                { value: "in_use", label: "Im Einsatz", count: count("in_use") },
                { value: "maintenance", label: "Wartung", count: count("maintenance") },
                { value: "breakdown", label: "Ausfall", count: count("breakdown") },
                {
                  value: "inactive",
                  label: "Inaktiv",
                  count: list.filter((v) => !v.active).length,
                },
              ]}
            />
          </div>
          {res.error ? (
            <ErrorState message={res.error} onRetry={res.reload} />
          ) : res.loading ? (
            <Skeleton className="m-4 h-48" />
          ) : (
            <DataTable
              rows={rows}
              rowKey={(v) => v.id}
              selected={selected}
              onRowClick={(v) => setSelected(v.id)}
              empty={<EmptyState title="Keine Fahrzeuge" />}
              columns={[
                {
                  key: "plate",
                  label: "Kennzeichen",
                  render: (v) => <span className="font-medium text-fg">{v.plate}</span>,
                },
                {
                  key: "type",
                  label: "Typ",
                  render: (v) => <span className="text-fg-muted">{v.type}</span>,
                },
                { key: "depot", label: "Depot", render: (v) => depotName(v.depot_id) },
                {
                  key: "cap",
                  label: "Kapazität",
                  align: "right",
                  render: (v) => `${v.pallets} Pal. · ${fmt.int(v.payload_kg)} kg`,
                },
                {
                  key: "av",
                  label: "Verfügbarkeit",
                  render: (v) => (
                    <Pill tone={AVAILABILITY[v.availability]?.tone ?? "idle"}>
                      {AVAILABILITY[v.availability]?.label ?? v.availability}
                    </Pill>
                  ),
                },
                {
                  key: "tour",
                  label: "Tour",
                  render: (v) => (
                    <span className="text-xs text-fg-muted">{v.tour_number ?? "–"}</span>
                  ),
                },
                {
                  key: "km",
                  label: "km-Stand",
                  align: "right",
                  render: (v) => fmt.int(v.odometer_km),
                },
                {
                  key: "wart",
                  label: "Wartung",
                  render: (v) => (
                    <span
                      className={`text-xs ${/fällig|überfällig/i.test(v.maintenance_status) ? "text-warn-text" : "text-fg-muted"}`}
                    >
                      {v.maintenance_status}
                    </span>
                  ),
                },
              ]}
            />
          )}
        </Card>
      </div>

      {current && meta && (
        <Drawer
          open
          onClose={() => setSelected(null)}
          title={
            <span className="flex items-center gap-2">
              {current.plate}
              <Pill tone={AVAILABILITY[current.availability]?.tone ?? "idle"}>
                {AVAILABILITY[current.availability]?.label}
              </Pill>
              {!current.active && <Pill tone="idle">inaktiv</Pill>}
            </span>
          }
          subtitle={`${current.type} · ${depotName(current.depot_id)}`}
        >
          <div className="flex flex-col gap-5 p-5 text-sm">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
              <div>
                <dt className="text-fg-subtle">Kapazität</dt>
                <dd className="text-fg">
                  {current.pallets} Paletten · {fmt.int(current.payload_kg)} kg ·{" "}
                  {current.volume_m3} m³
                </dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Führerscheinklasse</dt>
                <dd className="text-fg">{current.license_class}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Kilometerstand</dt>
                <dd className="text-fg">{fmt.int(current.odometer_km)} km</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Wartung</dt>
                <dd className="text-fg">{current.maintenance_status}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Nächste Wartung</dt>
                <dd className="text-fg">
                  {fmt.int(current.maintenance_due_km)} km
                  {current.maintenance_due_date ? ` / ${current.maintenance_due_date}` : ""}
                </dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Stammfahrer</dt>
                <dd className="text-fg">{driverName(current.driver_id)}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Telematik</dt>
                <dd className="text-fg">{current.telematics}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Aktuelle Tour</dt>
                <dd className="text-fg">{current.tour_number ?? "–"}</dd>
              </div>
              {current.notes && (
                <div className="col-span-2">
                  <dt className="text-fg-subtle">Notizen</dt>
                  <dd className="text-fg">{current.notes}</dd>
                </div>
              )}
            </dl>
            {can("masterdata") && (
              <div className="flex flex-wrap gap-2">
                <Button size="sm" icon={Pencil} onClick={() => setEditing(current)}>
                  Bearbeiten
                </Button>
                <Button size="sm" icon={Wrench} onClick={() => setMaint(true)}>
                  Wartung erfassen
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  icon={Trash2}
                  onClick={() => setConfirmDelete(true)}
                >
                  Löschen
                </Button>
              </div>
            )}
            <section>
              <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
                Wartungshistorie
              </h3>
              {current.maintenance_log.length === 0 ? (
                <p className="text-xs text-fg-subtle">Keine Einträge.</p>
              ) : (
                <ul className="flex flex-col gap-1 text-xs">
                  {current.maintenance_log.map((m, i) => (
                    <li key={`${m.day}-${i}`} className="flex flex-wrap gap-x-3">
                      <span className="tabular-nums text-fg">{m.day}</span>
                      <span className="font-medium text-fg">{m.kind}</span>
                      {m.odometer_km != null && (
                        <span className="text-fg-muted">{fmt.int(m.odometer_km)} km</span>
                      )}
                      {m.cost_eur != null && (
                        <span className="text-fg-muted">{fmt.eurExact(m.cost_eur)}</span>
                      )}
                      {m.note && <span className="text-fg-subtle">{m.note}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </Drawer>
      )}

      {editing && res.data && depots.data && drivers.data && (
        <VehicleDialog
          vehicle={editing === "new" ? null : editing}
          types={res.data.vehicle_types}
          depots={depots.data.depots}
          drivers={drivers.data.drivers}
          onClose={() => setEditing(null)}
          onSaved={(id) => {
            setEditing(null);
            setSelected(id);
            reload();
          }}
        />
      )}
      {maint && current && meta && (
        <MaintenanceDialog
          vehicle={current}
          today={meta.day}
          onClose={() => setMaint(false)}
          onSaved={() => {
            setMaint(false);
            reload();
          }}
        />
      )}
      <ConfirmDialog
        open={confirmDelete && current !== null}
        title={`${current?.plate ?? ""} löschen?`}
        message="Fahrzeuge mit Tourbezug können nicht gelöscht werden; setzen Sie diese stattdessen auf inaktiv."
        confirmLabel="Löschen"
        danger
        busy={busy === "delete"}
        onClose={() => setConfirmDelete(false)}
        onConfirm={async () => {
          if (!current) return;
          const r = await run(
            "delete",
            () => api("DELETE", `vehicles/${current.id}`),
            "Fahrzeug gelöscht",
          );
          setConfirmDelete(false);
          if (r) {
            setSelected(null);
            reload();
          }
        }}
      />
    </>
  );
}
