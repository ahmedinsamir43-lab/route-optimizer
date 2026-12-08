"use client";

import { CheckCheck, Send } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { api, enc } from "@/lib/tms/api";
import { fmt } from "@/lib/tms/format";
import { useResource } from "@/lib/tms/hooks";
import type { ChatMessage } from "@/lib/tms/types";

const QUICK: Record<"dispatch" | "driver", string[]> = {
  dispatch: ["Bitte melden Sie sich kurz.", "Bitte prüfen Sie Ihre Route.", "Danke, verstanden."],
  driver: ["Verstanden.", "Bin unterwegs.", "Bitte rufen Sie mich an."],
};

/**
 * Nachrichtenverlauf zwischen Disposition und einem Fahrer. Der Verlauf wird alle 5 s
 * abgefragt (kein Push-Dienst); eingehende Nachrichten werden beim Anzeigen als gelesen
 * markiert.
 */
export function MessageThread({
  mode,
  driverId,
  query = "",
  className = "",
}: {
  /** Sicht: Disposition oder Fahrer-App */
  mode: "dispatch" | "driver";
  driverId?: string;
  /** Fahrer-App: Abfrageparameter (Vorschau der Disposition mit ?driver_id=) */
  query?: string;
  className?: string;
}) {
  const path =
    mode === "dispatch"
      ? driverId
        ? `messages/${enc(driverId)}`
        : null
      : `driver/messages${query}`;
  const res = useResource<{ messages: ChatMessage[] }>(path, 5_000);
  const messages = res.data?.messages ?? [];
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const lastRead = useRef<string | null>(null);
  const reload = res.reload;

  // eingehende ungelesene Nachrichten als gelesen markieren
  const unreadIncoming = messages.filter((m) => m.sender !== mode && !m.read_at);
  const newestUnread = unreadIncoming.at(-1)?.id ?? null;
  useEffect(() => {
    if (!newestUnread || lastRead.current === newestUnread) return;
    lastRead.current = newestUnread;
    const req =
      mode === "dispatch"
        ? api("POST", "messages/read", { driver_id: driverId })
        : api("POST", `driver/messages/read${query}`, {});
    req.catch(() => undefined);
  }, [newestUnread, mode, driverId, query]);

  const count = messages.length;
  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight });
  }, [count]);

  const send = useCallback(
    async (value: string) => {
      const body = value.trim();
      if (!body) return;
      setBusy(true);
      setError(null);
      try {
        if (mode === "dispatch") {
          await api("POST", "messages", { driver_id: driverId, text: body });
        } else {
          await api("POST", `driver/messages${query}`, { text: body });
        }
        setText("");
        reload();
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        setBusy(false);
      }
    },
    [mode, driverId, query, reload],
  );

  return (
    <div className={`flex min-h-0 flex-col gap-2 ${className}`}>
      <div
        ref={list}
        className="flex max-h-80 min-h-32 flex-col gap-2 overflow-y-auto rounded-xl border border-line bg-surface-2/40 p-3"
        aria-live="polite"
      >
        {res.error && !res.data ? (
          <p className="text-xs text-bad-text">{res.error}</p>
        ) : count === 0 ? (
          <p className="m-auto text-xs text-fg-subtle">
            {res.data ? "Noch keine Nachrichten." : "Nachrichten werden geladen …"}
          </p>
        ) : (
          messages.map((m) => {
            const own = m.sender === mode;
            return (
              <div
                key={m.id}
                className={`flex max-w-[85%] flex-col gap-0.5 ${own ? "self-end items-end" : "self-start items-start"}`}
              >
                <p
                  className={`rounded-2xl px-3 py-2 text-sm whitespace-pre-wrap ${
                    own ? "bg-accent text-on-accent" : "border border-line bg-surface text-fg"
                  }`}
                >
                  {m.text}
                </p>
                <p className="flex items-center gap-1 text-[10px] text-fg-subtle tabular-nums">
                  {!own && <span>{m.author} ·</span>}
                  {fmt.dateTime(m.at)}
                  {own && m.read_at && (
                    <span className="inline-flex items-center gap-0.5 text-good-text">
                      <CheckCheck className="h-3 w-3" aria-hidden /> gelesen
                    </span>
                  )}
                </p>
              </div>
            );
          })
        )}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {QUICK[mode].map((q) => (
          <button
            key={q}
            type="button"
            disabled={busy}
            onClick={() => void send(q)}
            className="rounded-full border border-line px-2.5 py-1 text-[11px] text-fg-muted hover:bg-surface-2 disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>
      <form
        className="flex items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void send(text);
        }}
      >
        <textarea
          aria-label="Nachricht"
          rows={2}
          maxLength={1000}
          value={text}
          placeholder={
            mode === "dispatch" ? "Nachricht an den Fahrer …" : "Nachricht an die Disposition …"
          }
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send(text);
            }
          }}
          className="min-h-11 flex-1 resize-none rounded-lg border border-line bg-surface px-3 py-2 text-sm text-fg placeholder:text-fg-subtle focus:border-accent focus:outline-none"
        />
        <Button type="submit" variant="primary" icon={Send} busy={busy} disabled={!text.trim()}>
          Senden
        </Button>
      </form>
      {error && (
        <p role="alert" className="text-xs text-bad-text">
          {error}
        </p>
      )}
    </div>
  );
}

/** Dialog der Disposition: Nachrichten mit einem Fahrer. */
export function MessageDialog({
  driver,
  onClose,
}: {
  driver: { id: string; name: string } | null;
  onClose: () => void;
}) {
  return (
    <Dialog open={driver !== null} onClose={onClose} title={`Nachrichten · ${driver?.name ?? ""}`}>
      {driver && (
        <div className="flex flex-col gap-2">
          <MessageThread mode="dispatch" driverId={driver.id} />
          <p className="text-[11px] text-fg-subtle">
            Die Fahrer-App ruft Nachrichten regelmäßig ab und zeigt neue Nachrichten deutlich an.
            Für dringende Fälle zusätzlich anrufen.
          </p>
        </div>
      )}
    </Dialog>
  );
}
