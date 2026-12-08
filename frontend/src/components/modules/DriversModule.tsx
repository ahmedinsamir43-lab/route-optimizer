"use client";

import {
  CalendarOff,
  MessageSquare,
  Pencil,
  Plus,
  Smartphone,
  Trash2,
  Unlink,
  Users,
} from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { PageHeader } from "@/components/shell/AppShell";
import { PairDriverDialog } from "@/components/tms/PairDriverDialog";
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
import { DeviceBadge, DeviceDetails, LocationRequestButton } from "@/components/tms/DeviceStatus";
import { MessageDialog } from "@/components/tms/Messages";
import { DutyPanel } from "@/components/tms/DutyPanel";
import { Dialog, Drawer } from "@/components/ui/Overlay";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource } from "@/lib/tms/hooks";
import { LICENSES } from "@/lib/tms/labels";
import { driverTone } from "@/lib/tms/status";
import { useSession } from "@/lib/tms/session";
import type { DepotFull, DriverRow, Meta, VehicleRow } from "@/lib/tms/types";

interface DriverForm {
  name: string;
  phone: string;
  email: string;
  license_classes: string[];
  depot_id: string;
  shift_start: string;
  shift_end: string;
  vehicle_id: string;
  status: "available" | "unavailable" | "offline";
  active: boolean;
  notes: string;
}

function DriverDialog({
  driver,
  depots,
  vehicles,
  onClose,
  onSaved,
}: {
  driver: DriverRow | null;
  depots: DepotFull[];
  vehicles: VehicleRow[];
  onClose: () => void;
  onSaved: (id: string) => void;
}) {
  const [f, setF] = useState<DriverForm>(() => ({
    name: driver?.name ?? "",
    phone: driver?.phone ?? "",
    email: driver?.email ?? "",
    license_classes: driver?.license_classes ?? ["CE"],
    depot_id: driver?.depot_id ?? depots[0]?.id ?? "",
    shift_start: driver?.shift_start ?? "06:00",
    shift_end: driver?.shift_end ?? "16:00",
    vehicle_id: driver?.vehicle_id ?? "",
    status: (["available", "unavailable", "offline"].includes(driver?.status ?? "")
      ? driver?.status
      : "available") as DriverForm["status"],
    active: driver?.active ?? true,
    notes: driver?.notes ?? "",
  }));
  const { busy, run } = useAction();
  const set = (p: Partial<DriverForm>) => setF((x) => ({ ...x, ...p }));
  const save = async () => {
    const body = { ...f, vehicle_id: f.vehicle_id || null, notes: f.notes || null };
    const r = await run(
      "save",
      () =>
        driver
          ? api<{ driver: { id: string } }>("PUT", `drivers/${driver.id}`, body)
          : api<{ driver: { id: string } }>("POST", "drivers", body),
      driver ? "Fahrer gespeichert" : "Fahrer angelegt",
    );
    if (r) onSaved(r.driver.id);
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={driver ? `${driver.name} bearbeiten` : "Neuer Fahrer"}
      width="max-w-2xl"
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "save"}
            disabled={f.name.trim().length < 2 || !f.license_classes.length}
            onClick={save}
          >
            Speichern
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <FormGrid>
          <Field label="Name" required>
            {(id) => (
              <Input
                id={id}
                value={f.name}
                maxLength={80}
                onChange={(e) => set({ name: e.target.value })}
              />
            )}
          </Field>
          <Field label="Stammdepot" required>
            {(id) => (
              <Select
                id={id}
                value={f.depot_id}
                onChange={(e) => set({ depot_id: e.target.value })}
                options={depots.map((d) => ({ value: d.id, label: d.name }))}
              />
            )}
          </Field>
          <Field label="Telefon (dienstlich)">
            {(id) => (
              <Input
                id={id}
                value={f.phone}
                maxLength={40}
                onChange={(e) => set({ phone: e.target.value })}
              />
            )}
          </Field>
          <Field label="E-Mail (dienstlich)">
            {(id) => (
              <Input
                id={id}
                type="email"
                value={f.email}
                maxLength={120}
                onChange={(e) => set({ email: e.target.value })}
              />
            )}
          </Field>
          <Field label="Schichtbeginn" required>
            {(id) => (
              <Input
                id={id}
                type="time"
                value={f.shift_start}
                onChange={(e) => set({ shift_start: e.target.value })}
              />
            )}
          </Field>
          <Field label="Schichtende" required>
            {(id) => (
              <Input
                id={id}
                type="time"
                value={f.shift_end}
                onChange={(e) => set({ shift_end: e.target.value })}
              />
            )}
          </Field>
          <Field label="Stammfahrzeug">
            {(id) => (
              <Select
                id={id}
                value={f.vehicle_id}
                placeholder="keines"
                onChange={(e) => set({ vehicle_id: e.target.value })}
                options={vehicles
                  .filter((v) => v.active)
                  .map((v) => ({
                    value: v.id,
                    label: `${v.plate} · ${v.type} (Klasse ${v.license_class})`,
                  }))}
              />
            )}
          </Field>
          <Field label="Grundstatus" hint="Abwesenheiten bitte als Zeitraum erfassen">
            {(id) => (
              <Select
                id={id}
                value={f.status}
                onChange={(e) => set({ status: e.target.value as DriverForm["status"] })}
                options={[
                  { value: "available", label: "Verfügbar" },
                  { value: "unavailable", label: "Nicht verfügbar" },
                  { value: "offline", label: "Offline" },
                ]}
              />
            )}
          </Field>
        </FormGrid>
        <div>
          <p className="mb-1.5 text-xs font-medium text-fg-muted">Führerscheinklassen *</p>
          <div className="flex flex-wrap gap-4">
            {LICENSES.map((l) => (
              <Checkbox
                key={l}
                label={l}
                checked={f.license_classes.includes(l)}
                onChange={(on) =>
                  set({
                    license_classes: on
                      ? [...f.license_classes, l]
                      : f.license_classes.filter((x) => x !== l),
                  })
                }
              />
            ))}
          </div>
        </div>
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
        <p className="text-[11px] text-fg-subtle">
          Nur dienstliche Kontaktdaten erfassen (Datenminimierung, Art. 5 Abs. 1 lit. c DSGVO).
        </p>
      </div>
    </Dialog>
  );
}

function AbsenceDialog({
  driver,
  today,
  onClose,
  onSaved,
}: {
  driver: DriverRow;
  today: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [start, setStart] = useState(today);
  const [end, setEnd] = useState(today);
  const [reason, setReason] = useState("Urlaub");
  const { busy, run } = useAction();
  return (
    <Dialog
      open
      onClose={onClose}
      title={`Abwesenheit für ${driver.name}`}
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "abs"}
            disabled={!start || !end || end < start || reason.trim().length < 2}
            onClick={async () => {
              const r = await run(
                "abs",
                () => api("POST", `drivers/${driver.id}/absences`, { start, end, reason }),
                "Abwesenheit erfasst",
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
          <Field label="Von" required>
            {(id) => (
              <Input id={id} type="date" value={start} onChange={(e) => setStart(e.target.value)} />
            )}
          </Field>
          <Field label="Bis" required>
            {(id) => (
              <Input
                id={id}
                type="date"
                value={end}
                min={start}
                onChange={(e) => setEnd(e.target.value)}
              />
            )}
          </Field>
        </FormGrid>
        <Field
          label="Grund"
          required
          hint="Keine Gesundheitsdaten erfassen – z. B. „Abwesend“ statt Diagnose"
        >
          {(id) => (
            <Select
              id={id}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              options={["Urlaub", "Abwesend", "Schulung", "Freizeitausgleich", "Sonstiges"].map(
                (x) => ({ value: x, label: x }),
              )}
            />
          )}
        </Field>
        <p className="text-[11px] text-fg-subtle">
          Ist der Fahrer im Zeitraum bereits eingeplant, wird die Erfassung abgelehnt; die Touren
          sind zuvor umzudisponieren.
        </p>
      </div>
    </Dialog>
  );
}

/** Fahrerverwaltung: Stammdaten, Verfügbarkeit, Abwesenheiten, Lenkzeit-Schätzung. */
export function DriversModule() {
  const { can } = useSession();
  const { refresh } = useTms();
  const drivers = useResource<{ meta: Meta; drivers: DriverRow[] }>("drivers", 15_000);
  const depots = useResource<{ depots: DepotFull[] }>("depots");
  const vehicles = useResource<{ vehicles: VehicleRow[] }>("vehicles");
  const [filter, setFilter] = useState<"active" | "inactive" | "all">("active");
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<DriverRow | "new" | null>(null);
  const params = useSearchParams();
  // ?koppeln=1 (Schnellzugriff im Dashboard) öffnet den Kopplungsdialog direkt
  const [pairFor, setPairFor] = useState<string | null>(() =>
    params.get("koppeln") ? (params.get("fahrer") ?? "") : null,
  );
  const [absence, setAbsence] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [confirmUnpair, setConfirmUnpair] = useState(false);
  const [chat, setChat] = useState<{ id: string; name: string } | null>(null);
  const { busy, run } = useAction();
  const list = drivers.data?.drivers ?? [];
  const meta = drivers.data?.meta;
  const rows = list.filter((d) => filter === "all" || (filter === "active" ? d.active : !d.active));
  const current = list.find((d) => d.id === selected) ?? null;
  const depotName = (id: string) => depots.data?.depots.find((d) => d.id === id)?.name ?? id;
  const plate = (id: string | null) =>
    vehicles.data?.vehicles.find((v) => v.id === id)?.plate ?? "–";
  const reload = () => {
    drivers.reload();
    refresh();
  };

  return (
    <>
      <PageHeader
        title="Fahrer"
        description="Stammdaten, Verfügbarkeit, Abwesenheiten und geschätzte Lenkzeiten"
        actions={
          <>
            {can("dispatch") && (
              <Button icon={Smartphone} onClick={() => setPairFor("")}>
                Fahrergerät koppeln
              </Button>
            )}
            {can("masterdata") && (
              <Button
                variant="primary"
                icon={Plus}
                disabled={!depots.data || !vehicles.data}
                onClick={() => setEditing("new")}
              >
                Neuer Fahrer
              </Button>
            )}
          </>
        }
      />
      <div className="px-4 pb-8 sm:px-6">
        <Card
          title="Fahrerübersicht"
          icon={Users}
          subtitle={meta ? `${rows.length} Fahrer · Stand ${fmt.clock(meta.now)}` : undefined}
          actions={meta?.simulated ? <SimulatedBadge /> : null}
          bodyClassName="p-0"
        >
          <div className="border-b border-line px-4 py-3">
            <FilterChips
              value={filter}
              onChange={setFilter}
              options={[
                { value: "active", label: "Aktiv", count: list.filter((d) => d.active).length },
                {
                  value: "inactive",
                  label: "Inaktiv",
                  count: list.filter((d) => !d.active).length,
                },
                { value: "all", label: "Alle", count: list.length },
              ]}
            />
          </div>
          {drivers.error ? (
            <ErrorState message={drivers.error} onRetry={drivers.reload} />
          ) : drivers.loading ? (
            <Skeleton className="m-4 h-48" />
          ) : (
            <DataTable
              rows={rows}
              rowKey={(d) => d.id}
              selected={selected}
              onRowClick={(d) => setSelected(d.id)}
              empty={<EmptyState title="Keine Fahrer" />}
              columns={[
                {
                  key: "name",
                  label: "Name",
                  render: (d) => <span className="font-medium text-fg">{d.name}</span>,
                },
                {
                  key: "depot",
                  label: "Depot",
                  render: (d) => <span className="text-fg-muted">{depotName(d.depot_id)}</span>,
                },
                { key: "fs", label: "Führerschein", render: (d) => d.license_classes.join(", ") },
                {
                  key: "schicht",
                  label: "Schicht",
                  render: (d) => (
                    <span className="tabular-nums">
                      {d.shift_start}–{d.shift_end}
                    </span>
                  ),
                },
                {
                  key: "status",
                  label: "Status heute",
                  render: (d) => (
                    <span className="flex flex-col gap-0.5">
                      <Pill tone={driverTone(d.status)}>{statusLabel("driver", d.status)}</Pill>
                      {d.absence_reason && (
                        <span className="text-[11px] text-fg-subtle">{d.absence_reason}</span>
                      )}
                    </span>
                  ),
                },
                {
                  key: "geraet",
                  label: "Gerät",
                  render: (d) => (
                    <span className="inline-flex items-center gap-1.5">
                      <DeviceBadge device={d.device} binding={d.device_binding} />
                      {(d.unread_messages ?? 0) > 0 && (
                        <Pill tone="accent" title="Ungelesene Nachrichten des Fahrers">
                          {d.unread_messages} neu
                        </Pill>
                      )}
                    </span>
                  ),
                },
                {
                  key: "tour",
                  label: "Tour heute",
                  render: (d) => (
                    <span className="text-xs text-fg-muted">
                      {d.tours_today.map((t) => t.number).join(", ") || "–"}
                    </span>
                  ),
                },
                {
                  key: "lenk",
                  label: "Tageslenkzeit Rest",
                  align: "right",
                  render: (d) => (
                    <span
                      title={
                        d.drive_time_source === "protocol"
                          ? "Aus dem Tätigkeitsprotokoll der Fahrer-App – keine Tachographendaten"
                          : "Schätzung aus Planung und Verlauf – keine Tachographendaten"
                      }
                      className={d.duty_violations?.length ? "font-medium text-bad-text" : ""}
                    >
                      {d.drive_time_source === "protocol" ? "" : "ca. "}
                      {fmt.minutes(d.remaining_drive_day_minutes)}
                      {d.duty_violations?.length ? " · Verstoß" : ""}
                    </span>
                  ),
                },
                { key: "fzg", label: "Stammfahrzeug", render: (d) => plate(d.vehicle_id) },
              ]}
            />
          )}
          <p className="border-t border-line px-4 py-2 text-[11px] text-fg-subtle">
            Lenkzeiten stammen aus dem Tätigkeitsprotokoll der Fahrer-App bzw. sind, wenn keines
            vorliegt, aus Planung und Verlauf geschätzt („ca.“; Bezug: Art. 6–8 VO (EG) 561/2006).
            Sie ersetzen keine Tachographendaten und sind kein rechtsverbindlicher Nachweis.
          </p>
        </Card>
      </div>

      {current && meta && (
        <Drawer
          open
          onClose={() => setSelected(null)}
          title={
            <span className="flex items-center gap-2">
              {current.name}
              {!current.active && <Pill tone="idle">inaktiv</Pill>}
              {current.simulated && <SimulatedBadge />}
            </span>
          }
          subtitle={`${depotName(current.depot_id)} · Klassen ${current.license_classes.join(", ")}`}
        >
          <div className="flex flex-col gap-5 p-5 text-sm">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
              <div>
                <dt className="text-fg-subtle">Telefon</dt>
                <dd className="text-fg">{current.phone || "–"}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">E-Mail</dt>
                <dd className="truncate text-fg">{current.email || "–"}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Schicht</dt>
                <dd className="text-fg">
                  {current.shift_start}–{current.shift_end}
                </dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Stammfahrzeug</dt>
                <dd className="text-fg">{plate(current.vehicle_id)}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">
                  Gelenkt heute
                  {current.drive_time_source === "protocol" ? " (Protokoll)" : " (Schätzung)"}
                </dt>
                <dd className="text-fg">{fmt.minutes(current.driven_minutes)}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Touren (30 Tage)</dt>
                <dd className="text-fg">{current.completed_tours_30d}</dd>
              </div>
              {current.notes && (
                <div className="col-span-2">
                  <dt className="text-fg-subtle">Notizen</dt>
                  <dd className="text-fg">{current.notes}</dd>
                </div>
              )}
            </dl>
            <section className="flex flex-col gap-2 rounded-xl border border-line p-3">
              <h3 className="text-xs font-semibold tracking-wide text-fg-subtle uppercase">
                Fahrergerät
              </h3>
              <DeviceDetails device={current.device} binding={current.device_binding} />
              {can("dispatch") && current.device_binding && (
                <LocationRequestButton
                  driverId={current.id}
                  device={current.device}
                  onRefresh={drivers.reload}
                  className="self-start"
                />
              )}
              {can("dispatch") && current.device_binding && (
                <Button
                  size="sm"
                  variant="danger"
                  icon={Unlink}
                  className="self-start"
                  onClick={() => setConfirmUnpair(true)}
                >
                  Gerät entkoppeln
                </Button>
              )}
            </section>
            {can("dispatch") && current.active && (
              <div className="flex flex-wrap gap-2">
                {!current.device_binding && (
                  <Button
                    size="sm"
                    variant="primary"
                    icon={Smartphone}
                    onClick={() => setPairFor(current.id)}
                  >
                    Fahrer-App koppeln (QR-Code)
                  </Button>
                )}
                <Button
                  size="sm"
                  icon={MessageSquare}
                  onClick={() => setChat({ id: current.id, name: current.name })}
                >
                  Nachricht senden
                  {(current.unread_messages ?? 0) > 0 ? ` (${current.unread_messages} neu)` : ""}
                </Button>
              </div>
            )}
            {can("masterdata") && (
              <div className="flex flex-wrap gap-2">
                <Button size="sm" icon={Pencil} onClick={() => setEditing(current)}>
                  Bearbeiten
                </Button>
                <Button size="sm" icon={CalendarOff} onClick={() => setAbsence(true)}>
                  Abwesenheit erfassen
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
            {can("driver_app") && (
              <DutyPanel
                key={current.id}
                query={`?driver_id=${encodeURIComponent(current.id)}`}
                cacheKey={null}
                readOnly
              />
            )}
            <section>
              <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
                Touren heute
              </h3>
              {current.tours_today.length === 0 ? (
                <p className="text-xs text-fg-subtle">Keine Tour geplant.</p>
              ) : (
                <ul className="flex flex-col gap-1 text-xs">
                  {current.tours_today.map((t) => (
                    <li key={t.id} className="flex gap-3">
                      <span className="font-medium text-fg">{t.number}</span>
                      <span className="text-fg-muted tabular-nums">
                        {fmt.clock(t.start)}–{fmt.clock(t.end)}
                      </span>
                      <span className="text-fg-subtle">{statusLabel("tour", t.phase)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section>
              <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
                Abwesenheiten
              </h3>
              {current.absences.length === 0 ? (
                <p className="text-xs text-fg-subtle">Keine erfasst.</p>
              ) : (
                <ul className="flex flex-col gap-1 text-xs">
                  {current.absences.map((a, i) => (
                    <li key={`${a.start}-${i}`} className="flex items-center gap-3">
                      <span className="tabular-nums text-fg">
                        {a.start} – {a.end}
                      </span>
                      <span className="text-fg-muted">{a.reason}</span>
                      {can("masterdata") && (
                        <button
                          type="button"
                          aria-label="Abwesenheit entfernen"
                          disabled={busy !== null}
                          onClick={async () => {
                            const r = await run(
                              `abs-${i}`,
                              () => api("DELETE", `drivers/${current.id}/absences/${i}`),
                              "Abwesenheit entfernt",
                            );
                            if (r) reload();
                          }}
                          className="ml-auto rounded p-1 text-fg-subtle hover:text-bad-text"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden />
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </Drawer>
      )}

      {editing && depots.data && vehicles.data && (
        <DriverDialog
          driver={editing === "new" ? null : editing}
          depots={depots.data.depots}
          vehicles={vehicles.data.vehicles}
          onClose={() => setEditing(null)}
          onSaved={(id) => {
            setEditing(null);
            setSelected(id);
            reload();
          }}
        />
      )}
      {absence && current && meta && (
        <AbsenceDialog
          driver={current}
          today={meta.day}
          onClose={() => setAbsence(false)}
          onSaved={() => {
            setAbsence(false);
            reload();
          }}
        />
      )}
      <MessageDialog
        driver={chat}
        onClose={() => {
          setChat(null);
          drivers.reload();
        }}
      />
      <ConfirmDialog
        open={confirmUnpair && current !== null}
        title={`Gerät von ${current?.name ?? ""} entkoppeln?`}
        message="Die Fahrer-App auf diesem Gerät wird bei ihrer nächsten Anfrage abgemeldet und muss neu gekoppelt werden. Noch nicht übertragene Rückmeldungen des Geräts gehen dabei verloren."
        confirmLabel="Entkoppeln"
        danger
        busy={busy === "unpair"}
        onClose={() => setConfirmUnpair(false)}
        onConfirm={async () => {
          if (!current) return;
          const r = await run(
            "unpair",
            () => api("POST", `drivers/${current.id}/device/unpair`, {}),
            "Gerät entkoppelt",
          );
          setConfirmUnpair(false);
          if (r) reload();
        }}
      />
      <ConfirmDialog
        open={confirmDelete && current !== null}
        title={`${current?.name ?? ""} löschen?`}
        message="Fahrer mit Touren- oder Benutzerbezug können nicht gelöscht werden; setzen Sie diese stattdessen auf inaktiv."
        confirmLabel="Löschen"
        danger
        busy={busy === "delete"}
        onClose={() => setConfirmDelete(false)}
        onConfirm={async () => {
          if (!current) return;
          const r = await run(
            "delete",
            () => api("DELETE", `drivers/${current.id}`),
            "Fahrer gelöscht",
          );
          setConfirmDelete(false);
          if (r) {
            setSelected(null);
            reload();
          }
        }}
      />
      {pairFor !== null && (
        <PairDriverDialog
          key={pairFor}
          open
          driverId={pairFor || undefined}
          onClose={() => setPairFor(null)}
        />
      )}
    </>
  );
}
