"use client";

import { AlertOctagon, MessageSquare, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { MessageDialog } from "@/components/tms/Messages";
import { Button } from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";
import { useSession } from "@/lib/tms/session";
import type { Notification } from "@/lib/tms/types";

function readSet(key: string): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(key) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
}

function writeSet(key: string, value: Set<string>) {
  try {
    localStorage.setItem(key, JSON.stringify([...value].slice(-200)));
  } catch {
    /* Speicher nicht verfügbar */
  }
}

/**
 * Aufmerksamkeit für die Disposition: Fenster bei neu kritischen Touren (Ausfall,
 * Zeitfensterverletzung, Routenabweichung …) und Hinweis auf neue Fahrernachrichten.
 * Grundlage sind die alle 15 s geladenen Übersichtsdaten; quittierte Ereignisse werden je
 * Arbeitsbereich gemerkt und nicht erneut angezeigt.
 */
export function LiveAlerts() {
  const { overview } = useTms();
  const { principal, can } = useSession();
  const router = useRouter();
  const enabled = can("dispatch");
  const scope = principal ? `${principal.workspace}:${principal.sid ?? ""}` : "";
  const ackKey = `tms:ack-critical:${scope}`;
  const [acked, setAcked] = useState<{ key: string; ids: Set<string> }>({
    key: "",
    ids: new Set(),
  });
  // quittierte Ereignisse aus dem Gerätespeicher (je Arbeitsbereich bzw. Sandbox)
  const ackIds = enabled ? (acked.key === ackKey ? acked.ids : readSet(ackKey)) : null;
  const [chat, setChat] = useState<{ id: string; name: string } | null>(null);
  const [seenUnread, setSeenUnread] = useState<Record<string, number>>({});

  const critical = useMemo<Notification[]>(
    () =>
      enabled && ackIds
        ? (overview?.notifications ?? []).filter(
            (n) => n.severity === "critical" && n.tour_id && !ackIds.has(n.id),
          )
        : [],
    [overview, ackIds, enabled],
  );
  const acknowledge = () => {
    if (!ackIds) return;
    const next = new Set(ackIds);
    critical.forEach((n) => next.add(n.id));
    writeSet(ackKey, next);
    setAcked({ key: ackKey, ids: next });
  };

  // gelesene Nachrichten senken den Zähler: Merkwert nachziehen, damit die nächste neue
  // Nachricht wieder angezeigt wird (Zustandsanpassung während des Renderns)
  const lowered = (overview?.drivers ?? []).filter(
    (d) => d.id in seenUnread && seenUnread[d.id] > (d.unread_messages ?? 0),
  );
  if (lowered.length > 0) {
    setSeenUnread((s) => {
      const next = { ...s };
      lowered.forEach((d) => (next[d.id] = d.unread_messages ?? 0));
      return next;
    });
  }

  const unread = (overview?.drivers ?? []).filter(
    (d) => (d.unread_messages ?? 0) > (seenUnread[d.id] ?? 0),
  );

  if (!enabled) return null;
  return (
    <>
      <Dialog
        open={critical.length > 0 && chat === null}
        onClose={acknowledge}
        width="max-w-xl"
        title={
          <span className="flex items-center gap-2 text-bad-text">
            <AlertOctagon className="h-5 w-5" aria-hidden />
            {critical.length === 1 ? "Kritische Tour" : `${critical.length} kritische Ereignisse`}
          </span>
        }
        footer={
          <>
            <Button
              onClick={() => {
                acknowledge();
                router.push("/control-tower");
              }}
            >
              Control Tower
            </Button>
            <Button variant="primary" onClick={acknowledge}>
              Zur Kenntnis genommen
            </Button>
          </>
        }
      >
        <ul className="flex flex-col gap-3">
          {critical.map((n) => {
            const tour = overview?.tours.find((t) => t.id === n.tour_id);
            return (
              <li key={n.id} className="rounded-xl border border-bad/40 bg-bad-soft p-3">
                <p className="text-sm font-semibold text-fg">{n.title}</p>
                <p className="mt-0.5 text-xs text-fg-muted">{n.message}</p>
                {tour && (
                  <p className="mt-1 text-[11px] text-fg-subtle tabular-nums">
                    Nächster Stopp {tour.next_stop?.city ?? "–"} · ETA{" "}
                    {fmt.clock(tour.next_stop?.eta ?? null)} · Verspätung{" "}
                    {Math.round(tour.delay_minutes)} min
                  </p>
                )}
                {n.recommendations.length > 0 && (
                  <ul className="mt-1.5 list-disc pl-4 text-[11px] text-fg-muted">
                    {n.recommendations.map((r) => (
                      <li key={r.action}>
                        {r.label} – {r.reason}
                      </li>
                    ))}
                  </ul>
                )}
                <div className="mt-2 flex flex-wrap gap-2">
                  <Button
                    size="sm"
                    onClick={() => {
                      acknowledge();
                      router.push(`/?tour=${encodeURIComponent(n.tour_id ?? "")}`);
                    }}
                  >
                    Tour öffnen
                  </Button>
                  {tour?.driver && (
                    <Button size="sm" icon={MessageSquare} onClick={() => setChat(tour.driver)}>
                      Fahrer anschreiben
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </Dialog>

      {unread.length > 0 && chat === null && (
        <div
          role="status"
          className="fixed right-4 bottom-4 z-[1400] flex w-80 flex-col gap-2 rounded-2xl border border-accent/40 bg-surface p-3 shadow-card"
        >
          {unread.slice(0, 3).map((d) => (
            <div key={d.id} className="flex items-center gap-2">
              <MessageSquare className="h-4 w-4 shrink-0 text-accent-text" aria-hidden />
              <p className="min-w-0 flex-1 truncate text-sm text-fg">
                Neue Nachricht von <strong>{d.name}</strong>
              </p>
              <Button
                size="sm"
                variant="primary"
                onClick={() => setChat({ id: d.id, name: d.name })}
              >
                Öffnen
              </Button>
              <button
                type="button"
                aria-label="Hinweis schließen"
                onClick={() => setSeenUnread((s) => ({ ...s, [d.id]: d.unread_messages ?? 0 }))}
                className="rounded p-1 text-fg-subtle hover:bg-surface-2"
              >
                <X className="h-3.5 w-3.5" aria-hidden />
              </button>
            </div>
          ))}
        </div>
      )}

      <MessageDialog
        driver={chat}
        onClose={() => {
          if (chat) setSeenUnread((s) => ({ ...s, [chat.id]: Number.MAX_SAFE_INTEGER }));
          setChat(null);
        }}
      />
    </>
  );
}
