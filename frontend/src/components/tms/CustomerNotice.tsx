"use client";

import { CheckCircle2, Copy, Phone } from "lucide-react";
import { useState } from "react";

import { Button, Textarea } from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { api } from "@/lib/tms/api";
import { fmt } from "@/lib/tms/format";
import { useAction, useResource } from "@/lib/tms/hooks";

interface Draft {
  to: string | null;
  subject: string;
  body: string;
  channel: string;
  eta: string | null;
  planned_arrival?: string | null;
  phone?: string | null;
  contact_name?: string | null;
  sent: { at: string; note: string | null }[];
}

/**
 * Kundenbenachrichtigung zu einem Auftrag: Textvorschlag mit aktueller ETA, Telefonkontakt,
 * Versand wird nur vermerkt (kein E-Mail- oder SMS-Versand durch die Plattform).
 */
export function CustomerNotice({
  orderId,
  orderNumber,
  onClose,
  onSent,
}: {
  orderId: string;
  orderNumber: string;
  onClose: () => void;
  onSent?: () => void;
}) {
  const draft = useResource<Draft>(`orders/${orderId}/notification`);
  const { busy, run } = useAction();
  const [copied, setCopied] = useState(false);
  const d = draft.data;
  const mailto = d?.to
    ? `mailto:${d.to}?subject=${encodeURIComponent(d.subject)}&body=${encodeURIComponent(d.body)}`
    : null;
  return (
    <Dialog
      open
      onClose={onClose}
      title={`Kundenbenachrichtigung ${orderNumber}`}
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
                  () => api("POST", `orders/${orderId}/notification`, { subject: d.subject }),
                  "Als versendet vermerkt",
                );
                if (ok) {
                  draft.reload();
                  onSent?.();
                }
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
            {d.channel}. Die Plattform versendet keine E-Mails oder SMS; bitte den Text in Ihr
            E-Mail-Programm übernehmen bzw. telefonisch avisieren und den Versand hier vermerken.
          </p>
          <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
            <div>
              <dt className="text-fg-subtle">Ansprechpartner</dt>
              <dd className="text-fg">{d.contact_name ?? "nicht hinterlegt"}</dd>
            </div>
            <div>
              <dt className="text-fg-subtle">Telefon</dt>
              <dd>
                {d.phone ? (
                  <a
                    href={`tel:${d.phone}`}
                    className="inline-flex items-center gap-1 text-accent-text hover:underline"
                  >
                    <Phone className="h-3.5 w-3.5" aria-hidden /> {d.phone}
                  </a>
                ) : (
                  <span className="text-fg">nicht hinterlegt</span>
                )}
              </dd>
            </div>
            <div>
              <dt className="text-fg-subtle">E-Mail</dt>
              <dd>
                {mailto ? (
                  <a href={mailto} className="text-accent-text hover:underline">
                    {d.to}
                  </a>
                ) : (
                  <span className="text-fg">nicht hinterlegt</span>
                )}
              </dd>
            </div>
            {d.eta && (
              <div>
                <dt className="text-fg-subtle">Ankunft</dt>
                <dd className="text-fg tabular-nums">
                  Plan {fmt.clock(d.planned_arrival ?? null)} · ETA {fmt.clock(d.eta)}
                </dd>
              </div>
            )}
          </dl>
          <p className="font-medium text-fg">{d.subject}</p>
          <Textarea readOnly rows={9} value={d.body} aria-label="Nachrichtentext" />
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
