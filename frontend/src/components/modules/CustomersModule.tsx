"use client";

import { Building2, MapPinPlus, Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { FinancePanel } from "@/components/dashboard/FinancePanel";
import { PageHeader } from "@/components/shell/AppShell";
import { LocationField, emptyLocation, type LocationValue } from "@/components/tms/LocationField";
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
  Section,
  Select,
  Textarea,
} from "@/components/ui/Form";
import { Dialog, Drawer } from "@/components/ui/Overlay";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { api } from "@/lib/tms/api";
import { joinAddress } from "@/lib/tms/labels";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource } from "@/lib/tms/hooks";
import { useSession } from "@/lib/tms/session";
import type { Analytics, CustomerRow, DepotFull, Meta } from "@/lib/tms/types";

interface CustomerForm {
  name: string;
  segment: string;
  city: string;
  depot_id: string;
  contact_name: string;
  email: string;
  phone: string;
  price_base_eur: string;
  price_per_km_eur: string;
  price_per_pallet_eur: string;
  payment_terms_days: string;
  active: boolean;
  notes: string;
  sites: LocationValue[];
}

const SEGMENTS = [
  "Handel",
  "Industrie",
  "Lebensmittel",
  "Baustoffe",
  "Pharma",
  "Automotive",
  "E-Commerce",
  "Sonstige",
];

function CustomerDialog({
  customer,
  depots,
  onClose,
  onSaved,
}: {
  customer: CustomerRow | null;
  depots: DepotFull[];
  onClose: () => void;
  onSaved: (id: string) => void;
}) {
  const [f, setF] = useState<CustomerForm>(() => ({
    name: customer?.name ?? "",
    segment: customer?.segment ?? "Handel",
    city: customer?.city ?? "",
    depot_id: customer?.depot_id ?? "",
    contact_name: customer?.contact_name ?? "",
    email: customer?.email ?? "",
    phone: customer?.phone ?? "",
    price_base_eur: String(customer?.price_base_eur ?? 40),
    price_per_km_eur: String(customer?.price_per_km_eur ?? 1.15),
    price_per_pallet_eur: String(customer?.price_per_pallet_eur ?? 11),
    payment_terms_days: String(customer?.payment_terms_days ?? 30),
    active: customer?.active ?? true,
    notes: customer?.notes ?? "",
    sites: customer?.sites.map((s) => ({ ...s })) ?? [emptyLocation()],
  }));
  const { busy, run } = useAction();
  const set = (p: Partial<CustomerForm>) => setF((x) => ({ ...x, ...p }));
  const save = async () => {
    const body = {
      name: f.name,
      segment: f.segment,
      city: f.city || f.sites[0]?.city || "",
      depot_id: f.depot_id || null,
      contact_name: f.contact_name || null,
      email: f.email || null,
      phone: f.phone || null,
      price_base_eur: Number(f.price_base_eur),
      price_per_km_eur: Number(f.price_per_km_eur),
      price_per_pallet_eur: Number(f.price_per_pallet_eur),
      payment_terms_days: Number(f.payment_terms_days),
      active: f.active,
      notes: f.notes || null,
      sites: f.sites,
    };
    const r = await run(
      "save",
      () =>
        customer
          ? api<{ customer: { id: string } }>("PUT", `customers/${customer.id}`, body)
          : api<{ customer: { id: string } }>("POST", "customers", body),
      customer ? "Kunde gespeichert" : "Kunde angelegt",
    );
    if (r) onSaved(r.customer.id);
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={customer ? `${customer.name} bearbeiten` : "Neuer Kunde"}
      width="max-w-3xl"
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "save"}
            disabled={f.name.trim().length < 2 || !f.sites.every((s) => s.name && s.city)}
            onClick={save}
          >
            Speichern
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-5">
        <Section title="Stammdaten">
          <FormGrid>
            <Field label="Firmenname" required>
              {(id) => (
                <Input
                  id={id}
                  value={f.name}
                  maxLength={120}
                  onChange={(e) => set({ name: e.target.value })}
                />
              )}
            </Field>
            <Field label="Branche">
              {(id) => (
                <Select
                  id={id}
                  value={f.segment}
                  onChange={(e) => set({ segment: e.target.value })}
                  options={SEGMENTS.map((x) => ({ value: x, label: x }))}
                />
              )}
            </Field>
            <Field label="Sitz (Ort)">
              {(id) => (
                <Input
                  id={id}
                  value={f.city}
                  maxLength={80}
                  onChange={(e) => set({ city: e.target.value })}
                />
              )}
            </Field>
            <Field label="Betreuendes Depot">
              {(id) => (
                <Select
                  id={id}
                  value={f.depot_id}
                  placeholder="automatisch (nächstgelegen)"
                  onChange={(e) => set({ depot_id: e.target.value })}
                  options={depots.map((d) => ({ value: d.id, label: d.name }))}
                />
              )}
            </Field>
            <Field label="Ansprechpartner">
              {(id) => (
                <Input
                  id={id}
                  value={f.contact_name}
                  maxLength={80}
                  onChange={(e) => set({ contact_name: e.target.value })}
                />
              )}
            </Field>
            <Field label="E-Mail (für Benachrichtigungen)">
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
            <Field label="Telefon">
              {(id) => (
                <Input
                  id={id}
                  value={f.phone}
                  maxLength={40}
                  onChange={(e) => set({ phone: e.target.value })}
                />
              )}
            </Field>
            <Field label="Zahlungsziel (Tage)">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  max={180}
                  value={f.payment_terms_days}
                  onChange={(e) => set({ payment_terms_days: e.target.value })}
                />
              )}
            </Field>
          </FormGrid>
        </Section>
        <Section title="Preisliste (Frachtpreis = Grundpreis + km × Satz + Paletten × Satz)">
          <FormGrid cols={3}>
            <Field label="Grundpreis je Sendung (€)">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="0.01"
                  value={f.price_base_eur}
                  onChange={(e) => set({ price_base_eur: e.target.value })}
                />
              )}
            </Field>
            <Field label="Satz je km (€)" hint="Straßen-km Depot → Lieferort">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="0.01"
                  value={f.price_per_km_eur}
                  onChange={(e) => set({ price_per_km_eur: e.target.value })}
                />
              )}
            </Field>
            <Field label="Satz je Palette (€)">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="0.01"
                  value={f.price_per_pallet_eur}
                  onChange={(e) => set({ price_per_pallet_eur: e.target.value })}
                />
              )}
            </Field>
          </FormGrid>
        </Section>
        <Section title="Lieferstellen">
          {f.sites.map((site, i) => (
            <div key={i} className="flex flex-col gap-2 rounded-xl border border-line p-3">
              <LocationField
                value={site}
                nameLabel={`Lieferstelle ${i + 1}`}
                onChange={(v) => set({ sites: f.sites.map((s, k) => (k === i ? v : s)) })}
              />
              {f.sites.length > 1 && (
                <Button
                  size="sm"
                  variant="ghost"
                  icon={Trash2}
                  className="self-end"
                  onClick={() => set({ sites: f.sites.filter((_, k) => k !== i) })}
                >
                  Lieferstelle entfernen
                </Button>
              )}
            </div>
          ))}
          <Button
            size="sm"
            icon={MapPinPlus}
            className="self-start"
            disabled={f.sites.length >= 50}
            onClick={() => set({ sites: [...f.sites, emptyLocation()] })}
          >
            Lieferstelle hinzufügen
          </Button>
        </Section>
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
          label="Aktiv (für neue Aufträge auswählbar)"
          checked={f.active}
          onChange={(active) => set({ active })}
        />
      </div>
    </Dialog>
  );
}

/** Kunden & Finanzen: Kundenstamm, Preislisten, Lieferstellen, Wirtschaftlichkeit. */
export function CustomersModule() {
  const { can } = useSession();
  const { overview, updatedAt } = useTms();
  const customers = useResource<{ meta: Meta; customers: CustomerRow[] }>("customers");
  const depots = useResource<{ depots: DepotFull[] }>("depots");
  const analytics = useResource<Analytics>(can("finance") ? "analytics?period=month" : null);
  const [filter, setFilter] = useState<"active" | "inactive" | "all">("active");
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<CustomerRow | "new" | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const { busy, run } = useAction();
  const list = customers.data?.customers ?? [];
  const rows = list.filter((c) => filter === "all" || (filter === "active" ? c.active : !c.active));
  const current = list.find((c) => c.id === selected) ?? null;
  const stats = (id: string) => analytics.data?.by_customer.find((r) => r.key === id);
  const depotName = (id: string | null) =>
    depots.data?.depots.find((d) => d.id === id)?.name ?? "automatisch";

  return (
    <>
      <PageHeader
        title="Kunden & Finanzen"
        description="Kundenstamm mit Preislisten und Lieferstellen, Erlöse und Deckungsbeiträge"
        actions={
          can("customers") && (
            <Button
              variant="primary"
              icon={Plus}
              disabled={!depots.data}
              onClick={() => setEditing("new")}
            >
              Neuer Kunde
            </Button>
          )
        }
      />
      <div className="grid gap-4 px-4 pb-8 sm:px-6 xl:grid-cols-[minmax(0,1fr)_420px]">
        <Card
          title="Kunden"
          icon={Building2}
          subtitle={can("finance") ? "Erlös und Deckungsbeitrag der letzten 30 Tage" : undefined}
          actions={customers.data?.meta.simulated ? <SimulatedBadge /> : null}
          bodyClassName="p-0"
        >
          <div className="border-b border-line px-4 py-3">
            <FilterChips
              value={filter}
              onChange={setFilter}
              options={[
                { value: "active", label: "Aktiv", count: list.filter((c) => c.active).length },
                {
                  value: "inactive",
                  label: "Inaktiv",
                  count: list.filter((c) => !c.active).length,
                },
                { value: "all", label: "Alle", count: list.length },
              ]}
            />
          </div>
          {customers.error ? (
            <ErrorState message={customers.error} onRetry={customers.reload} />
          ) : customers.loading ? (
            <Skeleton className="m-4 h-48" />
          ) : (
            <DataTable
              rows={rows}
              rowKey={(c) => c.id}
              selected={selected}
              onRowClick={(c) => setSelected(c.id)}
              empty={<EmptyState title="Keine Kunden" />}
              columns={[
                {
                  key: "name",
                  label: "Kunde",
                  render: (c) => <span className="font-medium text-fg">{c.name}</span>,
                },
                {
                  key: "seg",
                  label: "Branche",
                  render: (c) => <span className="text-fg-muted">{c.segment}</span>,
                },
                { key: "city", label: "Sitz", render: (c) => c.city },
                {
                  key: "sites",
                  label: "Lieferstellen",
                  align: "right",
                  render: (c) => c.sites.length,
                },
                { key: "orders", label: "Aufträge", align: "right", render: (c) => c.open_orders },
                ...(can("finance")
                  ? [
                      {
                        key: "rev",
                        label: "Erlös 30 T.",
                        align: "right" as const,
                        render: (c: CustomerRow) => {
                          const s = stats(c.id);
                          return s ? fmt.eur(s.revenue) : "–";
                        },
                      },
                      {
                        key: "db",
                        label: "DB %",
                        align: "right" as const,
                        render: (c: CustomerRow) => {
                          const s = stats(c.id);
                          if (!s || s.margin_percent == null) return "–";
                          return (
                            <span className={s.margin_percent < 0 ? "text-bad-text" : ""}>
                              {fmt.pct(s.margin_percent)}
                            </span>
                          );
                        },
                      },
                    ]
                  : []),
              ]}
            />
          )}
          {can("finance") && analytics.data && (
            <p className="border-t border-line px-4 py-2 text-[11px] text-fg-subtle">
              {analytics.data.cost_allocation} [Methodik: Kostenträgerrechnung, Schlüsselung nach
              Palettenkilometern].
            </p>
          )}
        </Card>
        {can("finance") && overview && (
          <FinancePanel day={overview.meta.day} refreshKey={updatedAt} />
        )}
      </div>

      {current && (
        <Drawer
          open
          onClose={() => setSelected(null)}
          title={
            <span className="flex items-center gap-2">
              {current.name}
              {!current.active && <Pill tone="idle">inaktiv</Pill>}
            </span>
          }
          subtitle={`${current.segment} · ${current.city} · Depot: ${depotName(current.depot_id)}`}
        >
          <div className="flex flex-col gap-5 p-5 text-sm">
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
              <div>
                <dt className="text-fg-subtle">Ansprechpartner</dt>
                <dd className="text-fg">{current.contact_name ?? "–"}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">E-Mail</dt>
                <dd className="truncate text-fg">{current.email ?? "–"}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Telefon</dt>
                <dd className="text-fg">{current.phone ?? "–"}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Zahlungsziel</dt>
                <dd className="text-fg">{current.payment_terms_days} Tage</dd>
              </div>
              <div className="col-span-2">
                <dt className="text-fg-subtle">Preisliste</dt>
                <dd className="text-fg">
                  {fmt.eurExact(current.price_base_eur)} Grundpreis +{" "}
                  {fmt.eurExact(current.price_per_km_eur)}/km +{" "}
                  {fmt.eurExact(current.price_per_pallet_eur)}/Palette
                </dd>
              </div>
              {current.notes && (
                <div className="col-span-2">
                  <dt className="text-fg-subtle">Notizen</dt>
                  <dd className="text-fg">{current.notes}</dd>
                </div>
              )}
            </dl>
            {(() => {
              const s = stats(current.id);
              return s ? (
                <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                  {[
                    ["Zustellungen", fmt.int(s.deliveries)],
                    ["Termintreue", s.otd == null ? "–" : fmt.pct(s.otd)],
                    ["Erlös", fmt.eur(s.revenue)],
                    ["DB (geschlüsselt)", fmt.eur(s.margin)],
                  ].map(([l, v]) => (
                    <div key={l} className="rounded-lg bg-surface-2/60 px-2.5 py-1.5">
                      <p className="text-[10px] text-fg-subtle">{l} (30 T.)</p>
                      <p className="font-medium text-fg tabular-nums">{v}</p>
                    </div>
                  ))}
                </div>
              ) : null;
            })()}
            {can("customers") && (
              <div className="flex flex-wrap gap-2">
                <Button size="sm" icon={Pencil} onClick={() => setEditing(current)}>
                  Bearbeiten
                </Button>
                <Link
                  href="/auftraege?neu=1"
                  className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-line-strong px-2.5 text-xs font-medium text-fg hover:bg-surface-2"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden /> Auftrag anlegen
                </Link>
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
                Lieferstellen
              </h3>
              <ul className="flex flex-col gap-1 text-xs">
                {current.sites.map((s, i) => (
                  <li key={`${s.name}-${i}`}>
                    <span className="text-fg">{s.name}</span>
                    <span className="text-fg-subtle">
                      {" "}
                      · {joinAddress(s.address, s.city)} ({s.lat.toFixed(3)}, {s.lng.toFixed(3)})
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        </Drawer>
      )}

      {editing && depots.data && (
        <CustomerDialog
          customer={editing === "new" ? null : editing}
          depots={depots.data.depots}
          onClose={() => setEditing(null)}
          onSaved={(id) => {
            setEditing(null);
            setSelected(id);
            customers.reload();
          }}
        />
      )}
      <ConfirmDialog
        open={confirmDelete && current !== null}
        title={`${current?.name ?? ""} löschen?`}
        message="Kunden mit Aufträgen können nicht gelöscht werden; setzen Sie diese stattdessen auf inaktiv."
        confirmLabel="Löschen"
        danger
        busy={busy === "delete"}
        onClose={() => setConfirmDelete(false)}
        onConfirm={async () => {
          if (!current) return;
          const r = await run(
            "delete",
            () => api("DELETE", `customers/${current.id}`),
            "Kunde gelöscht",
          );
          setConfirmDelete(false);
          if (r) {
            setSelected(null);
            customers.reload();
          }
        }}
      />
    </>
  );
}
