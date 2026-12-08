"use client";

import {
  FileDown,
  History,
  KeyRound,
  Pencil,
  Plus,
  Save,
  Server,
  SlidersHorizontal,
  Trash2,
  Users,
  Warehouse,
} from "lucide-react";
import { useState } from "react";

import { PageHeader } from "@/components/shell/AppShell";
import { LocationField, type LocationValue } from "@/components/tms/LocationField";
import { Card } from "@/components/ui/Card";
import {
  Button,
  Checkbox,
  ConfirmDialog,
  DataTable,
  Field,
  FormGrid,
  Input,
  Select,
} from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { Pill } from "@/components/ui/Pill";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { downloadCsv } from "@/lib/tms/export";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource } from "@/lib/tms/hooks";
import { ENTITY, ROLE_LABEL, auditAction, joinAddress } from "@/lib/tms/labels";
import { useSession } from "@/lib/tms/session";
import type {
  AuditEntry,
  DepotFull,
  DriverRow,
  SettingsData,
  UserRow,
  VehicleType,
} from "@/lib/tms/types";

const PARAMS: { key: string; label: string; unit: string; hint?: string }[] = [
  {
    key: "fuel_price_eur_per_l",
    label: "Dieselpreis",
    unit: "€/l",
    hint: "netto; regelmäßig aktualisieren",
  },
  {
    key: "hourly_wage_eur",
    label: "Personalkosten Fahrer",
    unit: "€/h",
    hint: "Arbeitgeberkosten je Einsatzstunde",
  },
  {
    key: "detour_factor",
    label: "Umwegfaktor",
    unit: "×",
    hint: "Straßen-km = Luftlinie × Faktor (Schätzung ohne Routing-Dienst)",
  },
  {
    key: "co2_kg_per_l_diesel",
    label: "CO₂ je Liter Diesel",
    unit: "kg/l",
    hint: "Tank-to-Wheel; [Quelle erforderlich] für den verwendeten Faktor",
  },
  { key: "otd_target_percent", label: "Ziel Termintreue", unit: "%" },
  { key: "utilization_target_percent", label: "Ziel Auslastung", unit: "%" },
  { key: "risk_delay_minutes", label: "Schwelle Verspätungsrisiko", unit: "min" },
  { key: "critical_delay_minutes", label: "Schwelle kritische Verspätung", unit: "min" },
  { key: "drive_time_warning_minutes", label: "Warnung vor Lenkzeitende", unit: "min" },
  { key: "gps_stale_minutes", label: "GPS-Signal veraltet nach", unit: "min" },
  {
    key: "off_route_warning_km",
    label: "Routenabweichung: Warnung ab",
    unit: "km",
    hint: "Abstand der GPS-Position zur geplanten Strecke; mindestens 20 % der Teilstrecke",
  },
  {
    key: "off_route_critical_km",
    label: "Routenabweichung: kritisch ab",
    unit: "km",
    hint: "Tour wird kritisch eingestuft; mindestens 40 % der Teilstrecke",
  },
];

const VT_FIELDS: { key: keyof VehicleType; label: string }[] = [
  { key: "payload_kg", label: "Nutzlast kg" },
  { key: "pallets", label: "Paletten" },
  { key: "consumption_l_per_100km", label: "l/100 km" },
  { key: "cost_per_km_eur", label: "€/km Fzg." },
  { key: "fixed_cost_per_day_eur", label: "Fix €/Tag" },
  { key: "toll_eur_per_km", label: "Maut €/km" },
  { key: "avg_speed_kmh", label: "Ø km/h" },
];

function ParametersTab() {
  const { can } = useSession();
  const { refresh } = useTms();
  const res = useResource<SettingsData>("settings");
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [types, setTypes] = useState<VehicleType[] | null>(null);
  const { busy, run } = useAction();
  if (res.error) return <ErrorState message={res.error} onRetry={res.reload} />;
  if (!res.data) return <Skeleton className="h-64" />;
  const s = res.data.settings;
  const editable = can("settings");
  const value = (k: string) => draft[k] ?? String(s[k]);
  const changed = Object.keys(draft).filter((k) => Number(draft[k]) !== s[k]);
  const vt = types ?? s.vehicle_types;

  const save = async () => {
    const values: Record<string, unknown> = {};
    for (const k of changed) values[k] = Number(draft[k]);
    if (types) values.vehicle_types = types;
    const r = await run(
      "save",
      () => api("PUT", "settings", { values }),
      "Einstellungen gespeichert",
    );
    if (r) {
      setDraft({});
      setTypes(null);
      res.reload();
      refresh();
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <Card
        title="Kostensätze und Schwellenwerte"
        icon={SlidersHorizontal}
        subtitle="Wirken auf Planung, Kosten, Kennzahlen und Frühwarnungen"
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {PARAMS.map((p) => {
            const lim = res.data!.limits[p.key];
            return (
              <Field
                key={p.key}
                label={`${p.label} (${p.unit})`}
                hint={[p.hint, lim ? `zulässig ${lim.min}–${lim.max}` : null]
                  .filter(Boolean)
                  .join(" · ")}
              >
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    step="any"
                    min={lim?.min}
                    max={lim?.max}
                    disabled={!editable}
                    value={value(p.key)}
                    onChange={(e) => setDraft((d) => ({ ...d, [p.key]: e.target.value }))}
                  />
                )}
              </Field>
            );
          })}
        </div>
      </Card>
      <Card title="Fahrzeugtypen" subtitle="Kapazitäten und Kostensätze je Typ" bodyClassName="p-0">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-xs">
            <thead>
              <tr className="border-b border-line text-left text-[11px] text-fg-subtle uppercase">
                <th className="px-3 py-2 font-medium">Typ</th>
                <th className="px-3 py-2 font-medium">Klasse</th>
                {VT_FIELDS.map((f) => (
                  <th key={f.key} className="px-2 py-2 text-right font-medium">
                    {f.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {vt.map((t, i) => (
                <tr key={t.code} className="border-b border-line/60 last:border-0">
                  <td className="px-3 py-1.5 font-medium text-fg">{t.label}</td>
                  <td className="px-3 py-1.5 text-fg-muted">{t.license_class}</td>
                  {VT_FIELDS.map((f) => (
                    <td key={f.key} className="px-2 py-1">
                      <Input
                        aria-label={`${t.label} ${f.label}`}
                        type="number"
                        step="any"
                        min={0}
                        disabled={!editable}
                        value={String(t[f.key])}
                        className="w-24 text-right"
                        onChange={(e) =>
                          setTypes(
                            vt.map((x, k) =>
                              k === i ? { ...x, [f.key]: Number(e.target.value) } : x,
                            ),
                          )
                        }
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      {editable ? (
        <div className="flex items-center gap-3">
          <Button
            variant="primary"
            icon={Save}
            busy={busy === "save"}
            disabled={!changed.length && !types}
            onClick={save}
          >
            Speichern
          </Button>
          {(changed.length > 0 || types) && (
            <Button
              variant="ghost"
              onClick={() => {
                setDraft({});
                setTypes(null);
              }}
            >
              Verwerfen
            </Button>
          )}
          <span className="text-[11px] text-fg-subtle">
            Änderungen gelten für neue Planungen und Auswertungen; bereits geplante Touren behalten
            ihre Plankosten.
          </span>
        </div>
      ) : (
        <p className="text-xs text-fg-subtle">Nur Administratoren können Einstellungen ändern.</p>
      )}
    </div>
  );
}

function DepotDialog({
  depot,
  onClose,
  onSaved,
}: {
  depot: DepotFull | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState(depot?.name ?? "");
  const [loc, setLoc] = useState<LocationValue>(
    depot ? { ...depot.location } : { name: "", address: "", city: "", lat: null, lng: null },
  );
  const [from, setFrom] = useState(depot?.opening_from ?? "05:00");
  const [to, setTo] = useState(depot?.opening_to ?? "20:00");
  const [active, setActive] = useState(depot?.active ?? true);
  const { busy, run } = useAction();
  return (
    <Dialog
      open
      onClose={onClose}
      title={depot ? `${depot.name} bearbeiten` : "Neues Depot"}
      width="max-w-2xl"
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "save"}
            disabled={name.trim().length < 2 || !loc.city}
            onClick={async () => {
              const body = {
                code: depot ? null : code || null,
                name,
                location: { ...loc, name: loc.name || name },
                opening_from: from,
                opening_to: to,
                active,
              };
              const r = await run(
                "save",
                () =>
                  depot ? api("PUT", `depots/${depot.id}`, body) : api("POST", "depots", body),
                "Depot gespeichert",
              );
              if (r) onSaved();
            }}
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
                value={name}
                maxLength={120}
                onChange={(e) => setName(e.target.value)}
              />
            )}
          </Field>
          {!depot && (
            <Field
              label="Kürzel"
              hint="2–6 Großbuchstaben/Ziffern, z. B. MUC; bestimmt die Tournummern"
            >
              {(id) => (
                <Input
                  id={id}
                  value={code}
                  maxLength={6}
                  onChange={(e) => setCode(e.target.value.toUpperCase())}
                />
              )}
            </Field>
          )}
          <Field label="Öffnung von">
            {(id) => (
              <Input id={id} type="time" value={from} onChange={(e) => setFrom(e.target.value)} />
            )}
          </Field>
          <Field label="Öffnung bis">
            {(id) => (
              <Input id={id} type="time" value={to} onChange={(e) => setTo(e.target.value)} />
            )}
          </Field>
        </FormGrid>
        <LocationField value={loc} onChange={setLoc} nameLabel="Standortbezeichnung" />
        <Checkbox label="Aktiv" checked={active} onChange={setActive} />
      </div>
    </Dialog>
  );
}

function DepotsTab() {
  const { can } = useSession();
  const { refresh } = useTms();
  const res = useResource<{ depots: DepotFull[] }>("depots");
  const [editing, setEditing] = useState<DepotFull | "new" | null>(null);
  const [del, setDel] = useState<DepotFull | null>(null);
  const { busy, run } = useAction();
  const reload = () => {
    res.reload();
    refresh();
  };
  return (
    <Card
      title="Depots"
      icon={Warehouse}
      actions={
        can("masterdata") && (
          <Button size="sm" variant="primary" icon={Plus} onClick={() => setEditing("new")}>
            Neues Depot
          </Button>
        )
      }
      bodyClassName="p-0"
    >
      {res.error ? (
        <ErrorState message={res.error} onRetry={res.reload} />
      ) : !res.data ? (
        <Skeleton className="m-4 h-32" />
      ) : (
        <DataTable
          rows={res.data.depots}
          rowKey={(d) => d.id}
          empty={<EmptyState title="Keine Depots" />}
          columns={[
            {
              key: "name",
              label: "Depot",
              render: (d) => <span className="font-medium text-fg">{d.name}</span>,
            },
            {
              key: "addr",
              label: "Standort",
              render: (d) => joinAddress(d.location.address, d.location.city),
            },
            {
              key: "open",
              label: "Öffnungszeit",
              render: (d) => `${d.opening_from}–${d.opening_to}`,
            },
            {
              key: "act",
              label: "Status",
              render: (d) => (
                <Pill tone={d.active ? "good" : "idle"}>{d.active ? "aktiv" : "inaktiv"}</Pill>
              ),
            },
            {
              key: "x",
              label: "",
              render: (d) =>
                can("masterdata") && (
                  <span className="flex justify-end gap-1">
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={Pencil}
                      aria-label={`${d.name} bearbeiten`}
                      onClick={() => setEditing(d)}
                    />
                    <Button
                      size="sm"
                      variant="ghost"
                      icon={Trash2}
                      aria-label={`${d.name} löschen`}
                      onClick={() => setDel(d)}
                    />
                  </span>
                ),
            },
          ]}
        />
      )}
      {editing && (
        <DepotDialog
          depot={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            reload();
          }}
        />
      )}
      <ConfirmDialog
        open={del !== null}
        title={`${del?.name ?? ""} löschen?`}
        message="Depots mit Fahrzeugen, Fahrern, Aufträgen oder Touren können nicht gelöscht werden; bitte stattdessen deaktivieren."
        confirmLabel="Löschen"
        danger
        busy={busy === "del"}
        onClose={() => setDel(null)}
        onConfirm={async () => {
          if (!del) return;
          const r = await run("del", () => api("DELETE", `depots/${del.id}`), "Depot gelöscht");
          setDel(null);
          if (r) reload();
        }}
      />
    </Card>
  );
}

function UserDialog({
  user,
  drivers,
  onClose,
  onSaved,
}: {
  user: UserRow | null;
  drivers: DriverRow[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [email, setEmail] = useState(user?.email ?? "");
  const [name, setName] = useState(user?.name ?? "");
  const [role, setRole] = useState(user?.role ?? "dispatcher");
  const [driverId, setDriverId] = useState(user?.driver_id ?? "");
  const [password, setPassword] = useState("");
  const [active, setActive] = useState(user?.active ?? true);
  const { busy, run } = useAction();
  return (
    <Dialog
      open
      onClose={onClose}
      title={user ? `${user.name} bearbeiten` : "Neuer Benutzer"}
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "save"}
            disabled={
              name.trim().length < 2 ||
              (!user && (!email || password.length < 10)) ||
              (role === "driver" && !driverId) ||
              (password.length > 0 && password.length < 10)
            }
            onClick={async () => {
              const body = user
                ? {
                    name,
                    role,
                    driver_id: role === "driver" ? driverId : null,
                    active,
                    ...(password ? { password } : {}),
                  }
                : {
                    email,
                    name,
                    role,
                    driver_id: role === "driver" ? driverId : null,
                    active,
                    password,
                  };
              const r = await run(
                "save",
                () => (user ? api("PATCH", `users/${user.id}`, body) : api("POST", "users", body)),
                "Benutzer gespeichert",
              );
              if (r) onSaved();
            }}
          >
            Speichern
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {!user && (
          <Field label="E-Mail (Anmeldename)" required>
            {(id) => (
              <Input
                id={id}
                type="email"
                autoComplete="off"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            )}
          </Field>
        )}
        <Field label="Name" required>
          {(id) => (
            <Input id={id} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
          )}
        </Field>
        <Field label="Rolle" required>
          {(id) => (
            <Select
              id={id}
              value={role}
              onChange={(e) => setRole(e.target.value)}
              options={Object.entries(ROLE_LABEL).map(([value, label]) => ({ value, label }))}
            />
          )}
        </Field>
        {role === "driver" && (
          <Field label="Zugeordneter Fahrer" required>
            {(id) => (
              <Select
                id={id}
                value={driverId}
                placeholder="Fahrer wählen …"
                onChange={(e) => setDriverId(e.target.value)}
                options={drivers.map((d) => ({ value: d.id, label: d.name }))}
              />
            )}
          </Field>
        )}
        <Field
          label={user ? "Neues Passwort (optional)" : "Startpasswort"}
          required={!user}
          hint="Mindestens 10 Zeichen; dem Benutzer auf sicherem Weg mitteilen"
        >
          {(id) => (
            <Input
              id={id}
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Checkbox label="Aktiv (Anmeldung erlaubt)" checked={active} onChange={setActive} />
      </div>
    </Dialog>
  );
}

function UsersTab() {
  const { principal } = useSession();
  const res = useResource<{ users: UserRow[] }>("users");
  const drivers = useResource<{ drivers: DriverRow[] }>("drivers");
  const [editing, setEditing] = useState<UserRow | "new" | null>(null);
  return (
    <Card
      title="Benutzer und Rollen"
      icon={Users}
      subtitle={
        principal?.workspace === "demo"
          ? "Demo: Benutzer gelten nur in Ihrer Sandbox; Anmeldung im Betrieb nutzt die Betriebsbenutzer"
          : "Benutzer des Betriebs"
      }
      actions={
        <Button
          size="sm"
          variant="primary"
          icon={Plus}
          disabled={!drivers.data}
          onClick={() => setEditing("new")}
        >
          Neuer Benutzer
        </Button>
      }
      bodyClassName="p-0"
    >
      {res.error ? (
        <ErrorState message={res.error} onRetry={res.reload} />
      ) : !res.data ? (
        <Skeleton className="m-4 h-32" />
      ) : (
        <DataTable
          rows={res.data.users}
          rowKey={(u) => u.id}
          onRowClick={(u) => setEditing(u)}
          empty={
            <EmptyState
              title="Keine Benutzer"
              hint="Im Betrieb wird der erste Administrator über die Umgebungsvariable TMS_ADMIN_PASSWORD angelegt."
            />
          }
          columns={[
            {
              key: "name",
              label: "Name",
              render: (u) => <span className="font-medium text-fg">{u.name}</span>,
            },
            { key: "email", label: "E-Mail", render: (u) => u.email },
            { key: "role", label: "Rolle", render: (u) => ROLE_LABEL[u.role] ?? u.role },
            {
              key: "active",
              label: "Status",
              render: (u) => (
                <Pill tone={u.active ? "good" : "idle"}>{u.active ? "aktiv" : "gesperrt"}</Pill>
              ),
            },
            { key: "login", label: "Letzte Anmeldung", render: (u) => fmt.dateTime(u.last_login) },
          ]}
        />
      )}
      <div className="border-t border-line px-4 py-3 text-[11px] text-fg-subtle">
        <p className="mb-1 flex items-center gap-1.5 font-medium text-fg-muted">
          <KeyRound className="h-3.5 w-3.5" aria-hidden /> Rollen
        </p>
        Administrator: alle Rechte · Disponent: Aufträge, Disposition, Stammdaten, Ereignisse,
        Simulation · Controlling: Kennzahlen, Finanzen, Kunden, Protokoll (lesend) · Fahrer: nur
        Fahrer-App · Lesezugriff: alle operativen Ansichten ohne Änderungen.
      </div>
      {editing && drivers.data && (
        <UserDialog
          user={editing === "new" ? null : editing}
          drivers={drivers.data.drivers}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            res.reload();
          }}
        />
      )}
    </Card>
  );
}

function AuditTab() {
  const res = useResource<{ entries: AuditEntry[] }>("audit?limit=1000");
  const [q, setQ] = useState("");
  const rows = (res.data?.entries ?? []).filter(
    (e) =>
      !q ||
      [e.user, e.action, e.entity, e.entity_id ?? "", e.detail ?? ""]
        .join(" ")
        .toLowerCase()
        .includes(q.toLowerCase()),
  );
  return (
    <Card
      title="Änderungsprotokoll"
      icon={History}
      subtitle="Wer hat wann was geändert (unveränderlich, neueste zuerst)"
      actions={
        <>
          <Input
            aria-label="Protokoll durchsuchen"
            placeholder="Suche …"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="w-48"
          />
          <Button
            size="sm"
            icon={FileDown}
            disabled={!rows.length}
            onClick={() =>
              downloadCsv("aenderungsprotokoll.csv", [
                ["Zeitpunkt", "Benutzer", "Rolle", "Aktion", "Objekt", "ID", "Detail"],
                ...rows.map((e) => [
                  e.at,
                  e.user,
                  e.role,
                  e.action,
                  e.entity,
                  e.entity_id,
                  e.detail,
                ]),
              ])
            }
          >
            CSV
          </Button>
        </>
      }
      bodyClassName="p-0"
    >
      {res.error ? (
        <ErrorState message={res.error} onRetry={res.reload} />
      ) : !res.data ? (
        <Skeleton className="m-4 h-40" />
      ) : (
        <div className="max-h-[640px] overflow-y-auto">
          <DataTable
            rows={rows}
            rowKey={(e) => e.id}
            empty={<EmptyState title="Noch keine Einträge" />}
            columns={[
              {
                key: "at",
                label: "Zeitpunkt",
                render: (e) => (
                  <span className="tabular-nums text-fg-muted">{fmt.dateTime(e.at)}</span>
                ),
              },
              {
                key: "user",
                label: "Benutzer",
                render: (e) => (
                  <span>
                    {e.user}
                    <span className="block text-[10px] text-fg-subtle">
                      {ROLE_LABEL[e.role] ?? e.role}
                    </span>
                  </span>
                ),
              },
              {
                key: "obj",
                label: "Objekt",
                render: (e) =>
                  `${ENTITY[e.entity] ?? e.entity}${e.entity_id ? ` ${e.entity_id}` : ""}`,
              },
              {
                key: "act",
                label: "Aktion",
                render: (e) => <span className="text-fg">{auditAction(e.action)}</span>,
              },
              {
                key: "detail",
                label: "Detail",
                render: (e) => <span className="text-fg-subtle">{e.detail ?? ""}</span>,
              },
            ]}
          />
        </div>
      )}
    </Card>
  );
}

function SystemTab() {
  const { principal } = useSession();
  const res = useResource<SettingsData>("settings");
  const s = res.data;
  return (
    <Card title="System und Datenschutz" icon={Server}>
      {!s ? (
        <Skeleton className="h-32" />
      ) : (
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs text-fg-subtle">Arbeitsbereich</dt>
            <dd className="text-fg">
              {principal?.workspace === "demo"
                ? "Demo (eigene Sandbox, simulierte Daten, nicht gespeichert)"
                : "Betrieb (gespeicherte Daten)"}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-fg-subtle">Datenspeicher</dt>
            <dd className="text-fg">{s.storage}</dd>
          </div>
          <div>
            <dt className="text-xs text-fg-subtle">Adresssuche</dt>
            <dd className="text-fg">
              {s.geocoder === "nominatim"
                ? "OpenStreetMap Nominatim (kostenfrei, max. 1 Anfrage/s) mit Ortsverzeichnis als Rückfall"
                : "Ortsverzeichnis (offline)"}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-fg-subtle">Routing / Fahrzeiten</dt>
            <dd className="text-fg">{s.meta.routing}</dd>
          </div>
          <div className="sm:col-span-2 text-xs text-fg-muted">
            <p className="mb-1 font-medium text-fg">Hinweise</p>
            <ul className="list-disc space-y-1 pl-4">
              <li>
                Demo- und Betriebsdaten sind technisch getrennt; Demodaten sind durchgängig als
                simuliert gekennzeichnet.
              </li>
              <li>
                Lenk- und Ruhezeiten werden aus Planung und gemeldetem Verlauf geschätzt. GPS- oder
                App-Daten sind kein rechtsverbindlicher Nachweis und ersetzen keine
                Tachographendaten.
              </li>
              <li>
                Positionsdaten der Fahrer-App werden nur während einer gestarteten Tour übertragen.
                Aufbewahrungsfristen und Rechtsgrundlagen sind vor dem Produktiveinsatz mit dem
                Datenschutzbeauftragten festzulegen; eine vollständige rechtliche Prüfung ist nicht
                erfolgt.
              </li>
              <li>
                Kundenbenachrichtigungen werden als Entwurf erzeugt; ein E-Mail-Versand ist nicht
                angebunden.
              </li>
              <li>
                Externe kostenpflichtige Dienste werden nur im Modul „Tourenplanung“ auf
                ausdrücklichen Klick genutzt.
              </li>
            </ul>
          </div>
        </dl>
      )}
    </Card>
  );
}

type Tab = "params" | "depots" | "users" | "audit" | "system";

/** Einstellungen: Parameter, Depots, Benutzer, Protokoll, System. */
export function SettingsModule() {
  const { can } = useSession();
  const tabs: { value: Tab; label: string }[] = [
    { value: "params", label: "Parameter" },
    { value: "depots", label: "Depots" },
    ...(can("users") ? [{ value: "users" as Tab, label: "Benutzer" }] : []),
    ...(can("audit") ? [{ value: "audit" as Tab, label: "Protokoll" }] : []),
    { value: "system", label: "System" },
  ];
  const [tab, setTab] = useState<Tab>("params");
  return (
    <>
      <PageHeader
        title="Einstellungen"
        description="Kostensätze, Schwellenwerte, Depots, Benutzer und Rollen, Änderungsprotokoll"
        actions={<Segmented label="Bereich" value={tab} onChange={setTab} options={tabs} />}
      />
      <div className="px-4 pb-8 sm:px-6">
        {tab === "params" && <ParametersTab />}
        {tab === "depots" && <DepotsTab />}
        {tab === "users" && can("users") && <UsersTab />}
        {tab === "audit" && can("audit") && <AuditTab />}
        {tab === "system" && <SystemTab />}
      </div>
    </>
  );
}
