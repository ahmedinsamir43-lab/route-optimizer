"use client";

import {
  CheckCheck,
  ClipboardList,
  Eye,
  MessageSquarePlus,
  Phone,
  PlayCircle,
  RadioTower,
  RotateCcw,
  Sparkles,
  UserCheck,
} from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";

import { PageHeader } from "@/components/shell/AppShell";
import { ProposalView } from "@/components/tms/ProposalView";
import { Card } from "@/components/ui/Card";
import { Button, FilterChips, Input } from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource } from "@/lib/tms/hooks";
import { INCIDENT_STATUS, PROPOSAL_KIND, PROPOSAL_STATUS } from "@/lib/tms/labels";
import { severityTone } from "@/lib/tms/status";
import { useSession } from "@/lib/tms/session";
import type { Incident, Meta, Proposal } from "@/lib/tms/types";

type Filter = "active" | "open" | "acknowledged" | "in_progress" | "resolved" | "all";

const SEVERITY_LABEL = { critical: "Kritisch", warning: "Warnung", info: "Information" } as const;

function IncidentCard({
  incident,
  onChanged,
  onProposal,
}: {
  incident: Incident;
  onChanged: () => void;
  onProposal: (p: Proposal) => void;
}) {
  const { can, principal } = useSession();
  const { overview } = useTms();
  const { busy, run } = useAction();
  const [note, setNote] = useState("");
  const [expanded, setExpanded] = useState(
    incident.severity === "critical" && incident.status === "open",
  );
  const st = INCIDENT_STATUS[incident.status];
  const tour = overview?.tours.find((t) => t.id === incident.tour_id);
  const driver = overview?.drivers.find((d) => d.id === (incident.driver_id ?? tour?.driver?.id));
  const act = async (
    action: string,
    extra: Record<string, unknown> = {},
    msg = "Ereignis aktualisiert",
  ) => {
    const r = await run(
      action,
      () => api("POST", `incidents/${encodeURIComponent(incident.id)}`, { action, ...extra }),
      msg,
    );
    if (r) onChanged();
    return r;
  };
  const propose = async (kind: "reoptimize" | "replacement") => {
    if (!incident.tour_id) return;
    const r = await run(kind, () =>
      api<{ proposal: Proposal }>("POST", `tours/${incident.tour_id}/${kind}`, {}),
    );
    if (r) {
      onProposal(r.proposal);
      onChanged();
    }
  };

  return (
    <li className="rounded-xl border border-line bg-surface">
      <button
        type="button"
        onClick={() => setExpanded((e) => !e)}
        aria-expanded={expanded}
        className="flex w-full items-start gap-3 px-3.5 py-3 text-left"
      >
        <span
          className={`mt-1 h-2.5 w-2.5 shrink-0 rounded-full ${incident.severity === "critical" ? "bg-bad" : incident.severity === "warning" ? "bg-warn" : "bg-accent"}`}
          aria-hidden
        />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="text-sm font-medium text-fg">{incident.title}</span>
            <Pill tone={severityTone(incident.severity)} dot={false}>
              {SEVERITY_LABEL[incident.severity]}
            </Pill>
            <Pill tone={st.tone}>{st.label}</Pill>
            {incident.source === "driver_report" && (
              <Pill tone="violet" dot={false}>
                Fahrermeldung
              </Pill>
            )}
            {incident.simulated && <SimulatedBadge />}
          </span>
          <span className="mt-0.5 block text-xs text-fg-muted">{incident.message}</span>
          <span className="mt-0.5 block text-[11px] text-fg-subtle">
            seit {fmt.dateTime(incident.first_seen)}
            {incident.assignee && ` · zuständig: ${incident.assignee}`}
            {tour && ` · ${tour.number} (${tour.driver?.name ?? "–"})`}
          </span>
        </span>
      </button>
      {expanded && (
        <div className="flex flex-col gap-3 border-t border-line px-3.5 py-3">
          {incident.recommendations.length > 0 && (
            <div>
              <p className="mb-1.5 text-[11px] font-semibold tracking-wide text-fg-subtle uppercase">
                Handlungsempfehlungen
              </p>
              <ul className="flex flex-col gap-1.5">
                {incident.recommendations.map((r) => (
                  <li key={r.action} className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="min-w-0 flex-1 text-fg">
                      {r.label}
                      <span className="text-fg-subtle"> – {r.reason}</span>
                    </span>
                    {can("dispatch") &&
                      (r.action === "reoptimize" || r.action === "replacement") &&
                      incident.tour_id && (
                        <Button
                          size="sm"
                          variant="primary"
                          icon={Sparkles}
                          busy={busy === r.action}
                          onClick={() => propose(r.action as "reoptimize" | "replacement")}
                        >
                          Vorschlag berechnen
                        </Button>
                      )}
                    {r.action === "notify_customer" && (
                      <Link
                        href={
                          incident.order_id
                            ? `/auftraege?auftrag=${incident.order_id}`
                            : tour
                              ? `/disposition?date=${tour.service_date}&tour=${tour.id}`
                              : "/auftraege"
                        }
                        className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-line-strong px-2.5 font-medium text-fg hover:bg-surface-2"
                      >
                        <ClipboardList className="h-3.5 w-3.5" aria-hidden />{" "}
                        {incident.order_id ? "Auftrag öffnen" : "Tour öffnen"}
                      </Link>
                    )}
                    {(r.action === "contact_driver" || r.action === "plan_break") && driver && (
                      <span className="inline-flex items-center gap-1 text-fg-muted">
                        <Phone className="h-3.5 w-3.5" aria-hidden />
                        {driver.phone ? (
                          <a
                            className="text-accent-text hover:underline"
                            href={`tel:${driver.phone}`}
                          >
                            {driver.name}: {driver.phone}
                          </a>
                        ) : (
                          `${driver.name}: keine Telefonnummer`
                        )}
                      </span>
                    )}
                    {r.action === "plan_order" && (
                      <Link
                        href="/disposition"
                        className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-line-strong px-2.5 font-medium text-fg hover:bg-surface-2"
                      >
                        Zur Disposition
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {incident.notes.length > 0 && (
            <ul className="flex flex-col gap-1 rounded-lg bg-surface-2/60 px-3 py-2 text-xs">
              {incident.notes.map((n, i) => (
                <li key={`${n.at}-${i}`}>
                  <span className="text-fg-subtle tabular-nums">
                    {fmt.dateTime(n.at)} · {n.user}:
                  </span>{" "}
                  <span className="text-fg">{n.text}</span>
                </li>
              ))}
            </ul>
          )}
          {can("incidents") && (
            <>
              <div className="flex flex-wrap gap-2">
                {incident.status === "open" && (
                  <Button
                    size="sm"
                    icon={Eye}
                    busy={busy === "acknowledge"}
                    onClick={() => act("acknowledge", {}, "Zur Kenntnis genommen")}
                  >
                    Zur Kenntnis
                  </Button>
                )}
                {incident.status !== "in_progress" && incident.status !== "resolved" && (
                  <Button
                    size="sm"
                    icon={PlayCircle}
                    busy={busy === "start"}
                    onClick={() => act("start", {}, "In Bearbeitung")}
                  >
                    Bearbeiten
                  </Button>
                )}
                {incident.assignee !== principal?.name && incident.status !== "resolved" && (
                  <Button
                    size="sm"
                    icon={UserCheck}
                    busy={busy === "assign"}
                    onClick={() => act("assign", { assignee: principal?.name }, "Übernommen")}
                  >
                    Mir zuweisen
                  </Button>
                )}
                {incident.status !== "resolved" ? (
                  <Button
                    size="sm"
                    variant="primary"
                    icon={CheckCheck}
                    busy={busy === "resolve"}
                    onClick={() => act("resolve", { note: note || null }, "Als erledigt markiert")}
                  >
                    Erledigt
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    icon={RotateCcw}
                    busy={busy === "reopen"}
                    onClick={() => act("reopen", {}, "Wieder geöffnet")}
                  >
                    Wieder öffnen
                  </Button>
                )}
              </div>
              <form
                className="flex gap-2"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!note.trim()) return;
                  const r = await act("note", { note: note.trim() }, "Notiz gespeichert");
                  if (r) setNote("");
                }}
              >
                <Input
                  aria-label="Notiz"
                  placeholder="Notiz hinzufügen (z. B. Rücksprache mit Fahrer) …"
                  value={note}
                  maxLength={1000}
                  onChange={(e) => setNote(e.target.value)}
                />
                <Button
                  type="submit"
                  size="md"
                  icon={MessageSquarePlus}
                  busy={busy === "note"}
                  disabled={!note.trim()}
                >
                  Notiz
                </Button>
              </form>
              {incident.source === "rule" && incident.active && (
                <p className="text-[11px] text-fg-subtle">
                  Regelbasierte Ereignisse bleiben sichtbar, solange die Ursache besteht; „Erledigt“
                  dokumentiert die Bearbeitung.
                </p>
              )}
            </>
          )}
        </div>
      )}
    </li>
  );
}

/** Control Tower: Ereignisse mit Bearbeitungsstatus und Vorschläge zur Bestätigung. */
export function ControlTowerModule() {
  const { refresh } = useTms();
  const incidents = useResource<{ meta: Meta; incidents: Incident[] }>("incidents", 15_000);
  const proposals = useResource<{ proposals: Proposal[] }>("proposals", 15_000);
  const [filter, setFilter] = useState<Filter>("active");
  const [open, setOpen] = useState<Proposal | null>(null);
  const list = useMemo(() => incidents.data?.incidents ?? [], [incidents.data]);
  const visible = list.filter((i) =>
    filter === "all" ? true : filter === "active" ? i.status !== "resolved" : i.status === filter,
  );
  const reload = () => {
    incidents.reload();
    proposals.reload();
    refresh();
  };
  const pending = (proposals.data?.proposals ?? []).filter((p) => p.status === "pending");
  const recent = (proposals.data?.proposals ?? [])
    .filter((p) => p.status !== "pending")
    .slice(0, 8);
  const count = (pred: (i: Incident) => boolean) => list.filter(pred).length;

  return (
    <>
      <PageHeader
        title="Control Tower"
        description="Frühwarnung, Ereignisbearbeitung und Neuplanungsvorschläge mit Bestätigung durch den Disponenten"
      />
      <div className="grid gap-4 px-4 pb-8 sm:px-6 xl:grid-cols-[minmax(0,1fr)_400px]">
        <Card
          title="Ereignisse"
          icon={RadioTower}
          subtitle={`${count((i) => i.status !== "resolved" && i.severity === "critical")} kritisch · ${count((i) => i.status !== "resolved" && i.severity === "warning")} Warnungen`}
          actions={incidents.data?.meta.simulated ? <SimulatedBadge /> : null}
          bodyClassName="p-0"
        >
          <div className="border-b border-line px-4 py-3">
            <FilterChips
              value={filter}
              onChange={setFilter}
              options={[
                {
                  value: "active",
                  label: "Unerledigt",
                  count: count((i) => i.status !== "resolved"),
                },
                { value: "open", label: "Offen", count: count((i) => i.status === "open") },
                {
                  value: "acknowledged",
                  label: "Zur Kenntnis",
                  count: count((i) => i.status === "acknowledged"),
                },
                {
                  value: "in_progress",
                  label: "In Bearbeitung",
                  count: count((i) => i.status === "in_progress"),
                },
                {
                  value: "resolved",
                  label: "Erledigt",
                  count: count((i) => i.status === "resolved"),
                },
                { value: "all", label: "Alle", count: list.length },
              ]}
            />
          </div>
          <div className="p-3">
            {incidents.error ? (
              <ErrorState message={incidents.error} onRetry={incidents.reload} />
            ) : incidents.loading ? (
              <div className="flex flex-col gap-2">
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className="h-16" />
                ))}
              </div>
            ) : visible.length === 0 ? (
              <EmptyState title="Keine Ereignisse" hint="Alle Touren laufen im Plan." />
            ) : (
              <ul className="flex flex-col gap-2">
                {visible.map((i) => (
                  <IncidentCard key={i.id} incident={i} onChanged={reload} onProposal={setOpen} />
                ))}
              </ul>
            )}
          </div>
        </Card>

        <div className="flex flex-col gap-4">
          <Card
            title="Offene Vorschläge"
            icon={Sparkles}
            subtitle="Wirksam erst nach Bestätigung"
            bodyClassName="p-3"
          >
            {proposals.error ? (
              <ErrorState message={proposals.error} onRetry={proposals.reload} />
            ) : proposals.loading ? (
              <Skeleton className="h-24" />
            ) : pending.length === 0 ? (
              <EmptyState
                title="Keine offenen Vorschläge"
                hint="Vorschläge entstehen über Handlungsempfehlungen, das Tourdetail oder die Auto-Planung."
              />
            ) : (
              <ul className="flex flex-col gap-2">
                {pending.map((p) => (
                  <li key={p.id}>
                    <button
                      type="button"
                      onClick={() => setOpen(p)}
                      className="flex w-full flex-col rounded-xl border border-line px-3 py-2 text-left hover:bg-surface-2"
                    >
                      <span className="text-sm font-medium text-fg">{p.title}</span>
                      <span className="text-[11px] text-fg-subtle">
                        {PROPOSAL_KIND[p.kind]} · {fmt.dateTime(p.created_at)} · {p.created_by}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title="Zuletzt entschieden" bodyClassName="p-3">
            {recent.length === 0 ? (
              <p className="text-xs text-fg-subtle">Noch keine Entscheidungen.</p>
            ) : (
              <ul className="flex flex-col gap-1.5 text-xs">
                {recent.map((p) => (
                  <li key={p.id}>
                    <button
                      type="button"
                      onClick={() => setOpen(p)}
                      className="flex w-full items-center gap-2 text-left hover:underline"
                    >
                      <Pill tone={PROPOSAL_STATUS[p.status].tone} dot={false}>
                        {PROPOSAL_STATUS[p.status].label}
                      </Pill>
                      <span className="min-w-0 flex-1 truncate text-fg">{p.title}</span>
                      <span className="text-fg-subtle tabular-nums">
                        {fmt.clock(p.decided_at ?? p.created_at)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
      <Dialog
        open={open !== null}
        onClose={() => setOpen(null)}
        title={open?.title ?? ""}
        width="max-w-3xl"
      >
        {open && (
          <ProposalView
            proposal={open}
            onDecided={(p) => {
              setOpen(p);
              reload();
            }}
          />
        )}
      </Dialog>
    </>
  );
}
