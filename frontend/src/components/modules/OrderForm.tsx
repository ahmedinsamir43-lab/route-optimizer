"use client";

import { useState } from "react";

import { LocationField, emptyLocation, type LocationValue } from "@/components/tms/LocationField";
import {
  Button,
  Checkbox,
  Field,
  FormGrid,
  Input,
  Section,
  Select,
  Textarea,
} from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { api } from "@/lib/tms/api";
import { useAction } from "@/lib/tms/hooks";
import { REQUIREMENTS, berlinDate, berlinTime } from "@/lib/tms/labels";
import type { CustomerRow, DepotFull, OrderRow } from "@/lib/tms/types";

interface FormState {
  customer_id: string;
  depot_id: string;
  delivery: LocationValue;
  delivery_date: string;
  window_from: string;
  window_to: string;
  pallets: string;
  weight_kg: string;
  volume_m3: string;
  priority: "normal" | "high" | "urgent";
  requirements: string[];
  notes: string;
  reference: string;
  price_eur: string;
  unloading_minutes: string;
  status: "new" | "open";
}

function initial(order: OrderRow | null, today: string): FormState {
  if (!order) {
    return {
      customer_id: "",
      depot_id: "",
      delivery: emptyLocation(),
      delivery_date: today,
      window_from: "08:00",
      window_to: "16:00",
      pallets: "4",
      weight_kg: "1400",
      volume_m3: "",
      priority: "normal",
      requirements: [],
      notes: "",
      reference: "",
      price_eur: "",
      unloading_minutes: "",
      status: "open",
    };
  }
  return {
    customer_id: order.customer_id,
    depot_id: order.depot_id ?? "",
    delivery: { ...order.delivery },
    delivery_date: berlinDate(order.delivery_window_start),
    window_from: berlinTime(order.delivery_window_start),
    window_to: berlinTime(order.delivery_window_end),
    pallets: String(order.pallets),
    weight_kg: String(order.weight_kg),
    volume_m3: order.volume_m3 ? String(order.volume_m3) : "",
    priority: order.priority,
    requirements: order.requirements,
    notes: order.notes ?? "",
    reference: order.reference ?? "",
    price_eur: String(order.price_eur),
    unloading_minutes: String(order.unloading_minutes),
    status: order.status === "new" ? "new" : "open",
  };
}

const num = (v: string) => (v.trim() === "" ? null : Number(v.replace(",", ".")));

/** Anlegen und Bearbeiten eines Transportauftrags. */
export function OrderForm({
  open,
  order,
  customers,
  depots,
  today,
  onClose,
  onSaved,
}: {
  open: boolean;
  order: OrderRow | null;
  customers: CustomerRow[];
  depots: DepotFull[];
  today: string;
  onClose: () => void;
  onSaved: (o: { id: string; number: string }) => void;
}) {
  const [f, setF] = useState<FormState>(() => initial(order, today));
  const { busy, run } = useAction();
  const set = (patch: Partial<FormState>) => setF((x) => ({ ...x, ...patch }));
  const customer = customers.find((c) => c.id === f.customer_id);

  const pickCustomer = (id: string) => {
    const c = customers.find((x) => x.id === id);
    const site = c?.sites[0];
    set({
      customer_id: id,
      depot_id: c?.depot_id ?? f.depot_id,
      delivery: f.delivery.name || !site ? f.delivery : { ...site },
    });
  };

  const save = async () => {
    const body = {
      customer_id: f.customer_id,
      depot_id: f.depot_id || null,
      delivery: f.delivery,
      delivery_date: f.delivery_date,
      window_from: f.window_from,
      window_to: f.window_to,
      pallets: Number(f.pallets),
      weight_kg: num(f.weight_kg),
      volume_m3: num(f.volume_m3),
      priority: f.priority,
      requirements: f.requirements,
      notes: f.notes || null,
      reference: f.reference || null,
      price_eur: num(f.price_eur),
      unloading_minutes: num(f.unloading_minutes),
      status: f.status,
    };
    const res = await run(
      "save",
      () =>
        order
          ? api<{ order: { id: string; number: string } }>("PUT", `orders/${order.id}`, body)
          : api<{ order: { id: string; number: string } }>("POST", "orders", body),
      (r) =>
        order ? `Auftrag ${r.order.number} gespeichert` : `Auftrag ${r.order.number} angelegt`,
    );
    if (res) onSaved(res.order);
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={order ? `Auftrag ${order.number} bearbeiten` : "Neuer Transportauftrag"}
      width="max-w-3xl"
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "save"}
            disabled={!f.customer_id || !f.delivery.name || !f.delivery.city}
            onClick={save}
          >
            {order ? "Speichern" : "Auftrag anlegen"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-5">
        <Section title="Kunde">
          <FormGrid>
            <Field label="Kunde" required>
              {(id) => (
                <Select
                  id={id}
                  value={f.customer_id}
                  placeholder="Kunde wählen …"
                  onChange={(e) => pickCustomer(e.target.value)}
                  options={customers
                    .filter((c) => c.active || c.id === f.customer_id)
                    .map((c) => ({ value: c.id, label: `${c.name} (${c.city})` }))}
                />
              )}
            </Field>
            <Field label="Ausführendes Depot" hint="leer = Depot des Kunden bzw. nächstgelegenes">
              {(id) => (
                <Select
                  id={id}
                  value={f.depot_id}
                  placeholder="automatisch"
                  onChange={(e) => set({ depot_id: e.target.value })}
                  options={depots
                    .filter((d) => d.active)
                    .map((d) => ({ value: d.id, label: d.name }))}
                />
              )}
            </Field>
            <Field label="Kundenreferenz (Bestell-/Lieferscheinnr.)">
              {(id) => (
                <Input
                  id={id}
                  value={f.reference}
                  maxLength={60}
                  onChange={(e) => set({ reference: e.target.value })}
                />
              )}
            </Field>
            {customer && customer.sites.length > 1 && (
              <Field label="Gespeicherte Lieferstelle übernehmen">
                {(id) => (
                  <Select
                    id={id}
                    value=""
                    placeholder="Lieferstelle wählen …"
                    onChange={(e) => {
                      const site = customer.sites[Number(e.target.value)];
                      if (site) set({ delivery: { ...site } });
                    }}
                    options={customer.sites.map((s, i) => ({
                      value: String(i),
                      label: `${s.name}, ${s.city}`,
                    }))}
                  />
                )}
              </Field>
            )}
          </FormGrid>
        </Section>

        <Section title="Lieferstelle">
          <LocationField
            value={f.delivery}
            onChange={(delivery) => set({ delivery })}
            nameLabel="Empfänger"
          />
        </Section>

        <Section title="Termin">
          <FormGrid cols={3}>
            <Field label="Liefertag" required>
              {(id) => (
                <Input
                  id={id}
                  type="date"
                  value={f.delivery_date}
                  onChange={(e) => set({ delivery_date: e.target.value })}
                />
              )}
            </Field>
            <Field label="Zeitfenster von" required>
              {(id) => (
                <Input
                  id={id}
                  type="time"
                  value={f.window_from}
                  onChange={(e) => set({ window_from: e.target.value })}
                />
              )}
            </Field>
            <Field label="Zeitfenster bis" required>
              {(id) => (
                <Input
                  id={id}
                  type="time"
                  value={f.window_to}
                  onChange={(e) => set({ window_to: e.target.value })}
                />
              )}
            </Field>
          </FormGrid>
        </Section>

        <Section title="Sendung">
          <FormGrid cols={3}>
            <Field label="Paletten (EPAL)" required hint="1–34">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={1}
                  max={34}
                  value={f.pallets}
                  onChange={(e) => set({ pallets: e.target.value })}
                />
              )}
            </Field>
            <Field label="Gewicht (kg)" required>
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={1}
                  value={f.weight_kg}
                  onChange={(e) => set({ weight_kg: e.target.value })}
                />
              )}
            </Field>
            <Field label="Volumen (m³)" hint="leer = aus Paletten geschätzt">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="0.1"
                  value={f.volume_m3}
                  onChange={(e) => set({ volume_m3: e.target.value })}
                />
              )}
            </Field>
            <Field label="Priorität">
              {(id) => (
                <Select
                  id={id}
                  value={f.priority}
                  onChange={(e) => set({ priority: e.target.value as FormState["priority"] })}
                  options={[
                    { value: "normal", label: "Normal" },
                    { value: "high", label: "Hoch" },
                    { value: "urgent", label: "Dringend" },
                  ]}
                />
              )}
            </Field>
            <Field label="Entladezeit (min)" hint="leer = Pauschale + je Palette">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  max={240}
                  value={f.unloading_minutes}
                  onChange={(e) => set({ unloading_minutes: e.target.value })}
                />
              )}
            </Field>
            <Field label="Frachtpreis (€)" hint="leer = laut Preisliste des Kunden">
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={0}
                  step="0.01"
                  value={f.price_eur}
                  onChange={(e) => set({ price_eur: e.target.value })}
                />
              )}
            </Field>
          </FormGrid>
          <div className="flex flex-wrap gap-x-4 gap-y-2">
            {REQUIREMENTS.map((r) => (
              <Checkbox
                key={r}
                label={r}
                checked={f.requirements.includes(r)}
                onChange={(on) =>
                  set({
                    requirements: on
                      ? [...f.requirements, r]
                      : f.requirements.filter((x) => x !== r),
                  })
                }
              />
            ))}
          </div>
          <Field label="Hinweise für Disposition und Fahrer">
            {(id) => (
              <Textarea
                id={id}
                value={f.notes}
                maxLength={1000}
                onChange={(e) => set({ notes: e.target.value })}
              />
            )}
          </Field>
          {!order && (
            <Checkbox
              label="Als Entwurf anlegen (Status „Neu“, noch nicht zur Disposition freigegeben)"
              checked={f.status === "new"}
              onChange={(on) => set({ status: on ? "new" : "open" })}
            />
          )}
        </Section>
      </div>
    </Dialog>
  );
}
