"use client";

import {
  Ban,
  CheckCircle2,
  ClipboardList,
  Copy,
  FileDown,
  FileUp,
  Mail,
  Pencil,
  Plus,
  RotateCcw,
  Search,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/shell/AppShell";
import { Card } from "@/components/ui/Card";
import {
  Button,
  ConfirmDialog,
  DataTable,
  FilterChips,
  Input,
  Textarea,
} from "@/components/ui/Form";
import { Dialog, Drawer } from "@/components/ui/Overlay";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { downloadCsv } from "@/lib/tms/export";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource } from "@/lib/tms/hooks";
import { ORDER_STATUS_TONE, PRIORITY, berlinDate, joinAddress } from "@/lib/tms/labels";
import { useSession } from "@/lib/tms/session";
import type { CustomerRow, DepotFull, Meta, OrderRow } from "@/lib/tms/types";
import { OrderForm } from "./OrderForm";

type Filter = "active" | "new" | "open" | "planned" | "running" | "delivered" | "cancelled" | "all";

const GROUPS: Record<Filter, string[] | null> = {
  active: ["new", "open", "planned", "assigned", "pickup", "in_transit", "delayed"],
  new: ["new"],
  open: ["open"],
  planned: ["planned", "assigned"],
  running: ["pickup", "in_transit", "delayed"],
  delivered: ["delivered"],
  cancelled: ["cancelled"],
  all: null,
};

const FILTER_LABEL: Record<Filter, string> = {
  active: "Aktiv",
  new: "Neu",
  open: "Offen (zu disponieren)",
  planned: "Eingeplant",
  running: "Unterwegs",
  delivered: "Zugestellt",
  cancelled: "Storniert",
  all: "Alle",
};

const CSV_TEMPLATE = `kunde;empfaenger;lieferadresse;ort;lat;lng;datum;von;bis;paletten;gewicht_kg;prioritaet;referenz;hinweise
Beispielkunde GmbH;Filiale Nord;Musterstraße 1, 50667;Köln;;;TT.MM.JJJJ;08:00;12:00;4;1400;normal;PO-4711;Rampe 3`;

function NotificationDialog({ order, onClose }: { order: OrderRow; onClose: () => void }) {
  const draft = useResource<{
    to: string | null;
    subject: string;
    body: string;
    channel: string;
    sent: { at: string; note: string | null }[];
  }>(`orders/${order.id}/notification`);
  const { busy, run } = useAction();
  const [copied, setCopied] = useState(false);
  const d = draft.data;
  return (
    <Dialog
      open
      onClose={onClose}
      title={`Kundenbenachrichtigung ${order.number}`}
      width="max-w-2xl"
      footer={
        d && (
          <>
            <Button
              icon={Copy}
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(`${d.subject}\n\n${d.body}`);
                  setCopied(true);
                } catch {
                  setCopied(false);
                }
              }}
            >
              {copied ? "Kopiert" : "Text kopieren"}
            </Button>
            <Button
              variant="primary"
              icon={CheckCircle2}
              busy={busy === "sent"}
              onClick={async () => {
                const ok = await run(
                  "sent",
                  () => api("POST", `orders/${order.id}/notification`, { subject: d.subject }),
                  "Als versendet vermerkt",
                );
                if (ok) draft.reload();
              }}
            >
              Als versendet vermerken
            </Button>
          </>
        )
      }
    >
      {draft.error ? (
        <ErrorState message={draft.error} onRetry={draft.reload} />
      ) : !d ? (
        <Skeleton className="h-48" />
      ) : (
        <div className="flex flex-col gap-3 text-sm">
          <p className="rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-xs text-warn-text">
            {d.channel}. Die Plattform versendet keine E-Mails; bitte den Text in Ihr
            E-Mail-Programm übernehmen und den Versand hier vermerken.
          </p>
          <p className="text-xs text-fg-subtle">
            An: {d.to ?? "keine E-Mail-Adresse beim Kunden hinterlegt"}
          </p>
          <p className="font-medium text-fg">{d.subject}</p>
          <Textarea readOnly rows={9} value={d.body} />
          {d.sent.length > 0 && (
            <p className="text-xs text-fg-subtle">
              Bereits vermerkt: {d.sent.map((x) => fmt.dateTime(x.at)).join(", ")}
            </p>
          )}
        </div>
      )}
    </Dialog>
  );
}

function ImportDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [content, setContent] = useState("");
  const [result, setResult] = useState<{
    valid: number;
    errors: { line: number; error: string }[];
    created: string[];
    dry_run: boolean;
  } | null>(null);
  const { busy, run } = useAction();
  const submit = async (dry: boolean) => {
    const r = await run(
      dry ? "check" : "import",
      () => api<NonNullable<typeof result>>("POST", "orders/import", { content, dry_run: dry }),
      dry
        ? undefined
        : (x) =>
            x.created.length ? `${x.created.length} Aufträge importiert` : "Nichts importiert",
    );
    if (r) {
      setResult(r);
      if (!dry && r.created.length) onDone();
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title="Aufträge importieren (CSV)"
      width="max-w-3xl"
      footer={
        <>
          <Button onClick={onClose}>Schließen</Button>
          <Button busy={busy === "check"} disabled={!content.trim()} onClick={() => submit(true)}>
            Prüfen
          </Button>
          <Button
            variant="primary"
            busy={busy === "import"}
            disabled={!result || result.errors.length > 0 || result.valid === 0 || !result.dry_run}
            onClick={() => submit(false)}
          >
            {result && result.valid ? `${result.valid} Aufträge importieren` : "Importieren"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3 text-sm">
        <p className="text-xs text-fg-subtle">
          Trennzeichen Semikolon oder Komma, erste Zeile mit Spaltennamen, höchstens 500 Zeilen. Der
          Kunde wird über den Namen zugeordnet; Orte ohne Koordinaten müssen im Ortsverzeichnis
          enthalten sein. Es wird erst importiert, wenn alle Zeilen fehlerfrei sind.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-line-strong px-3 text-sm font-medium text-fg hover:bg-surface-2">
            <FileUp className="h-4 w-4" aria-hidden /> Datei wählen
            <input
              type="file"
              accept=".csv,text/csv,text/plain"
              className="sr-only"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (file) {
                  setContent(await file.text());
                  setResult(null);
                }
              }}
            />
          </label>
          <Button
            size="sm"
            variant="ghost"
            icon={FileDown}
            onClick={() =>
              downloadCsv(
                "auftraege-vorlage.csv",
                CSV_TEMPLATE.split("\n").map((l) => l.split(";")),
              )
            }
          >
            Vorlage herunterladen
          </Button>
        </div>
        <Textarea
          rows={8}
          className="font-mono text-xs"
          placeholder={CSV_TEMPLATE}
          value={content}
          onChange={(e) => {
            setContent(e.target.value);
            setResult(null);
          }}
        />
        {result && (
          <div
            className={`rounded-lg border px-3 py-2 text-xs ${
              result.errors.length ? "border-bad/40 bg-bad-soft" : "border-good-line bg-good-soft"
            }`}
          >
            <p className="font-medium text-fg">
              {result.created.length
                ? `${result.created.length} Aufträge angelegt.`
                : `${result.valid} gültige Zeile(n), ${result.errors.length} Fehler.`}
            </p>
            {result.errors.length > 0 && (
              <ul className="mt-1 max-h-40 overflow-y-auto text-bad-text">
                {result.errors.map((e) => (
                  <li key={e.line}>
                    Zeile {e.line}: {e.error}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}

function OrderDrawer({
  order,
  meta,
  onClose,
  onEdit,
  onChanged,
}: {
  order: OrderRow;
  meta: Meta;
  onClose: () => void;
  onEdit: () => void;
  onChanged: () => void;
}) {
  const { can } = useSession();
  const { busy, run } = useAction();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [notify, setNotify] = useState(false);
  const status = order.status;
  const editable = !["delivered", "cancelled", "pickup", "in_transit", "delayed"].includes(status);
  const setStatus = async (target: string, note?: string) => {
    const r = await run(
      target,
      () => api("POST", `orders/${order.id}/status`, { status: target, note: note || null }),
      target === "cancelled" ? "Auftrag storniert" : "Status geändert",
    );
    if (r) onChanged();
    return r;
  };
  return (
    <Drawer
      open
      onClose={onClose}
      title={
        <span className="flex flex-wrap items-center gap-2">
          {order.number}
          <Pill tone={ORDER_STATUS_TONE[status] ?? "idle"}>{statusLabel("order", status)}</Pill>
          {meta.simulated && <SimulatedBadge />}
        </span>
      }
      subtitle={`${order.customer} · ${order.delivery.name}, ${order.delivery_city}`}
    >
      <div className="flex flex-col gap-5 p-5 text-sm">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
          <Item label="Liefertermin" value={fmt.dateTime(order.delivery_window_start)} />
          <Item label="Zeitfenster bis" value={fmt.clock(order.delivery_window_end)} />
          <Item label="Adresse" value={joinAddress(order.delivery_address, order.delivery_city)} />
          <Item label="Abholung (Depot)" value={order.pickup_city} />
          <Item
            label="Ladung"
            value={`${order.pallets} Paletten · ${fmt.int(order.weight_kg)} kg · ${fmt.one(order.volume_m3)} m³`}
          />
          <Item label="Entladezeit" value={`${Math.round(order.unloading_minutes)} min`} />
          <Item label="Priorität" value={PRIORITY[order.priority]?.label ?? order.priority} />
          <Item label="Frachtpreis" value={fmt.eurExact(order.price_eur)} />
          <Item label="Kundenreferenz" value={order.reference ?? "–"} />
          <Item
            label="Tour"
            value={
              order.tour_id ? (
                <Link
                  className="text-accent-text hover:underline"
                  href={`/disposition?date=${berlinDate(order.delivery_window_start)}&tour=${order.tour_id}`}
                >
                  {order.tour_number}
                </Link>
              ) : (
                "nicht eingeplant"
              )
            }
          />
          {order.requirements.length > 0 && (
            <Item label="Anforderungen" value={order.requirements.join(", ")} />
          )}
          {order.notes && <Item label="Hinweise" value={order.notes} />}
        </dl>

        {can("orders") && (
          <div className="flex flex-wrap gap-2 border-t border-line pt-4">
            {editable && (
              <Button size="sm" icon={Pencil} onClick={onEdit}>
                Bearbeiten
              </Button>
            )}
            {status === "new" && (
              <Button
                size="sm"
                variant="primary"
                icon={CheckCircle2}
                busy={busy === "open"}
                onClick={() => setStatus("open", "zur Disposition freigegeben")}
              >
                Zur Disposition freigeben
              </Button>
            )}
            {status === "cancelled" && (
              <Button
                size="sm"
                icon={RotateCcw}
                busy={busy === "open"}
                onClick={() => setStatus("open", "reaktiviert")}
              >
                Reaktivieren
              </Button>
            )}
            {status !== "cancelled" && status !== "delivered" && (
              <Button size="sm" icon={Mail} onClick={() => setNotify(true)}>
                Kunde benachrichtigen
              </Button>
            )}
            {editable && (
              <Button size="sm" variant="ghost" icon={Ban} onClick={() => setConfirmCancel(true)}>
                Stornieren
              </Button>
            )}
          </div>
        )}

        <section>
          <h3 className="mb-2 text-xs font-semibold tracking-wide text-fg-subtle uppercase">
            Statushistorie
          </h3>
          <ul className="flex flex-col gap-1 text-xs text-fg-muted">
            {[...order.history].reverse().map((h, i) => (
              <li key={`${h.at}-${i}`} className="flex gap-3">
                <span className="w-32 shrink-0 text-fg-subtle tabular-nums">
                  {fmt.dateTime(h.at)}
                </span>
                <span>
                  {h.status === "notified"
                    ? "Kunde benachrichtigt"
                    : statusLabel("order", h.status)}
                  {h.note && <span className="text-fg-subtle"> – {h.note}</span>}
                </span>
              </li>
            ))}
          </ul>
        </section>
      </div>
      <ConfirmDialog
        open={confirmCancel}
        title={`Auftrag ${order.number} stornieren?`}
        message={
          order.tour_id
            ? "Der Auftrag wird aus der geplanten Tour entfernt; die Tour wird neu berechnet."
            : "Der Auftrag wird storniert und nicht mehr disponiert."
        }
        confirmLabel="Stornieren"
        danger
        withReason
        busy={busy === "cancelled"}
        onClose={() => setConfirmCancel(false)}
        onConfirm={async (reason) => {
          await setStatus("cancelled", reason);
          setConfirmCancel(false);
        }}
      />
      {notify && <NotificationDialog order={order} onClose={() => setNotify(false)} />}
    </Drawer>
  );
}

function Item({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-fg-subtle">{label}</dt>
      <dd className="text-fg">{value}</dd>
    </div>
  );
}

/** Auftragsmanagement: Liste, Filter, Anlage, Bearbeitung, Status, Import, Export. */
export function OrdersModule() {
  const params = useSearchParams();
  const router = useRouter();
  const { can } = useSession();
  const { refresh } = useTms();
  const orders = useResource<{ meta: Meta; orders: OrderRow[] }>("orders");
  const customers = useResource<{ customers: CustomerRow[] }>("customers");
  const depots = useResource<{ depots: DepotFull[] }>("depots");
  const [filter, setFilter] = useState<Filter>("active");
  const [query, setQuery] = useState("");
  const [day, setDay] = useState("");
  const [selected, setSelected] = useState<string | null>(params.get("auftrag"));
  const [editing, setEditing] = useState<OrderRow | null | "new">(
    params.get("neu") === "1" ? "new" : null,
  );
  const [importing, setImporting] = useState(false);

  const all = useMemo(() => orders.data?.orders ?? [], [orders.data]);
  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    const group = GROUPS[filter];
    return all.filter(
      (o) =>
        (!group || group.includes(o.status)) &&
        (!day || berlinDate(o.delivery_window_start) === day) &&
        (!q ||
          [
            o.number,
            o.customer,
            o.delivery_city,
            o.delivery.name,
            o.reference ?? "",
            o.tour_number ?? "",
          ]
            .join(" ")
            .toLowerCase()
            .includes(q)),
    );
  }, [all, filter, query, day]);
  const counts = useMemo(() => {
    const c = {} as Record<Filter, number>;
    for (const k of Object.keys(GROUPS) as Filter[]) {
      const g = GROUPS[k];
      c[k] = all.filter((o) => !g || g.includes(o.status)).length;
    }
    return c;
  }, [all]);

  const reload = () => {
    orders.reload();
    refresh();
  };
  const current = all.find((o) => o.id === selected) ?? null;
  const meta = orders.data?.meta;
  const closeForm = () => {
    setEditing(null);
    if (params.get("neu")) router.replace("/auftraege");
  };

  const exportCsv = () =>
    downloadCsv(`auftraege-${meta?.day ?? "export"}.csv`, [
      [
        "Auftrag",
        "Kunde",
        "Empfänger",
        "Ort",
        "Liefertag",
        "von",
        "bis",
        "Paletten",
        "kg",
        "Priorität",
        "Status",
        "Tour",
        "Preis EUR",
        "Referenz",
      ],
      ...visible.map((o) => [
        o.number,
        o.customer,
        o.delivery.name,
        o.delivery_city,
        berlinDate(o.delivery_window_start),
        fmt.clock(o.delivery_window_start),
        fmt.clock(o.delivery_window_end),
        o.pallets,
        o.weight_kg,
        PRIORITY[o.priority]?.label ?? o.priority,
        statusLabel("order", o.status),
        o.tour_number ?? "",
        o.price_eur,
        o.reference ?? "",
      ]),
    ]);

  return (
    <>
      <PageHeader
        title="Auftragsmanagement"
        description="Transportaufträge anlegen, importieren, freigeben und an die Disposition übergeben"
        actions={
          <>
            <Button icon={FileDown} onClick={exportCsv} disabled={!visible.length}>
              Export
            </Button>
            {can("orders") && (
              <>
                <Button icon={FileUp} onClick={() => setImporting(true)}>
                  Import
                </Button>
                <Button
                  variant="primary"
                  icon={Plus}
                  disabled={!customers.data || !depots.data}
                  onClick={() => setEditing("new")}
                >
                  Neuer Auftrag
                </Button>
              </>
            )}
          </>
        }
      />
      <div className="px-4 pb-8 sm:px-6">
        <Card
          title="Aufträge"
          icon={ClipboardList}
          subtitle={
            meta ? `${visible.length} von ${all.length} · Stand ${fmt.clock(meta.now)}` : undefined
          }
          actions={meta?.simulated ? <SimulatedBadge /> : null}
          bodyClassName="p-0"
        >
          <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3">
            <FilterChips
              value={filter}
              onChange={setFilter}
              options={(Object.keys(GROUPS) as Filter[]).map((k) => ({
                value: k,
                label: FILTER_LABEL[k],
                count: counts[k],
              }))}
            />
            <div className="ml-auto flex flex-wrap items-center gap-2">
              <Input
                type="date"
                aria-label="Liefertag"
                value={day}
                onChange={(e) => setDay(e.target.value)}
                className="w-40"
              />
              <div className="relative">
                <Search
                  className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-fg-subtle"
                  aria-hidden
                />
                <Input
                  aria-label="Aufträge durchsuchen"
                  placeholder="Nr., Kunde, Ort, Referenz …"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  className="w-64 pl-8"
                />
              </div>
            </div>
          </div>
          {orders.error ? (
            <ErrorState message={orders.error} onRetry={orders.reload} />
          ) : orders.loading ? (
            <div className="flex flex-col gap-2 p-4">
              {[0, 1, 2, 3, 4].map((i) => (
                <Skeleton key={i} className="h-9" />
              ))}
            </div>
          ) : (
            <DataTable
              rows={visible}
              rowKey={(o) => o.id}
              selected={selected}
              onRowClick={(o) => setSelected(o.id)}
              empty={
                <EmptyState
                  title="Keine Aufträge"
                  hint="Filter anpassen oder einen neuen Auftrag anlegen."
                />
              }
              columns={[
                {
                  key: "nr",
                  label: "Auftrag",
                  render: (o) => <span className="font-medium text-fg">{o.number}</span>,
                },
                {
                  key: "kunde",
                  label: "Kunde",
                  render: (o) => <span className="text-fg-muted">{o.customer}</span>,
                },
                {
                  key: "ziel",
                  label: "Lieferstelle",
                  render: (o) => (
                    <span>
                      <span className="text-fg">{o.delivery_city}</span>
                      <span className="block text-[11px] text-fg-subtle">{o.delivery.name}</span>
                    </span>
                  ),
                },
                {
                  key: "fenster",
                  label: "Zeitfenster",
                  render: (o) => (
                    <span className="tabular-nums">
                      {fmt.dateTime(o.delivery_window_start)}–{fmt.clock(o.delivery_window_end)}
                    </span>
                  ),
                },
                {
                  key: "pal",
                  label: "Pal. / kg",
                  align: "right",
                  render: (o) => `${o.pallets} / ${fmt.int(o.weight_kg)}`,
                },
                {
                  key: "prio",
                  label: "Priorität",
                  render: (o) =>
                    o.priority === "normal" ? (
                      <span className="text-xs text-fg-subtle">Normal</span>
                    ) : (
                      <Pill tone={PRIORITY[o.priority].tone} dot={false}>
                        {PRIORITY[o.priority].label}
                      </Pill>
                    ),
                },
                {
                  key: "status",
                  label: "Status",
                  render: (o) => (
                    <Pill tone={ORDER_STATUS_TONE[o.status] ?? "idle"}>
                      {statusLabel("order", o.status)}
                    </Pill>
                  ),
                },
                {
                  key: "tour",
                  label: "Tour",
                  render: (o) => (
                    <span className="text-xs text-fg-muted">{o.tour_number ?? "–"}</span>
                  ),
                },
                {
                  key: "preis",
                  label: "Preis",
                  align: "right",
                  render: (o) => fmt.eur(o.price_eur),
                },
              ]}
            />
          )}
        </Card>
      </div>

      {current && meta && (
        <OrderDrawer
          order={current}
          meta={meta}
          onClose={() => setSelected(null)}
          onEdit={() => setEditing(current)}
          onChanged={reload}
        />
      )}
      {editing !== null && customers.data && depots.data && meta && (
        <OrderForm
          open
          key={editing === "new" ? "new" : editing.id}
          order={editing === "new" ? null : editing}
          customers={customers.data.customers}
          depots={depots.data.depots}
          today={meta.day}
          onClose={closeForm}
          onSaved={(o) => {
            closeForm();
            setSelected(o.id);
            reload();
          }}
        />
      )}
      {importing && <ImportDialog onClose={() => setImporting(false)} onDone={reload} />}
    </>
  );
}
