"use client";

import {
  Ban,
  CalendarRange,
  FlaskConical,
  PlayCircle,
  Send,
  Sparkles,
  Truck,
  Undo2,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Button, ConfirmDialog, Field, Input, Select } from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { useAction } from "@/lib/tms/hooks";
import { useSession } from "@/lib/tms/session";
import type { Proposal, TourRow } from "@/lib/tms/types";
import { ProposalView } from "./ProposalView";

const SCENARIOS = [
  { value: "traffic", label: "Stau / Verkehrsbehinderung", minutes: true },
  { value: "unplanned_stop", label: "Ungeplanter Halt", minutes: true },
  { value: "deviation", label: "Routenabweichung", minutes: true },
  { value: "gps_lost", label: "GPS-Signalverlust", minutes: false },
  { value: "breakdown", label: "Panne (Standzeit, danach Weiterfahrt)", minutes: true },
  { value: "clear", label: "Störung aufheben", minutes: false },
];

/**
 * Operative Aktionen einer Tour. Änderungen an laufenden Touren entstehen als Vorschlag und
 * werden erst nach Bestätigung durch den Disponenten wirksam.
 */
export function TourActions({ tour, onChanged }: { tour: TourRow; onChanged?: () => void }) {
  const { can, principal } = useSession();
  const { refresh } = useTms();
  const { busy, run } = useAction();
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [confirm, setConfirm] = useState<null | "cancel" | "unrelease">(null);
  const [scenarioOpen, setScenarioOpen] = useState(false);
  const [scenario, setScenario] = useState("traffic");
  const [minutes, setMinutes] = useState("30");

  if (!can("dispatch") && !can("simulation")) return null;
  const done = () => {
    refresh();
    onChanged?.();
  };
  const status = tour.stored_status;
  const started = tour.started;
  const finished = ["completed", "cancelled"].includes(status) || tour.status === "completed";
  const aborted = status === "aborted";

  const post = async (key: string, path: string, body: unknown, msg: string) => {
    const r = await run(key, () => api("POST", path, body), msg);
    if (r) done();
    return r;
  };
  const propose = async (key: string, path: string) => {
    const r = await run(key, () => api<{ proposal: Proposal }>("POST", path, {}));
    if (r) {
      setProposal(r.proposal);
      done();
    }
  };
  const sc = SCENARIOS.find((x) => x.value === scenario)!;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {can("dispatch") && !started && status === "draft" && (
          <Button
            size="sm"
            variant="primary"
            icon={Send}
            busy={busy === "release"}
            onClick={() => post("release", `tours/${tour.id}/release`, {}, "Tour freigegeben")}
          >
            Freigeben
          </Button>
        )}
        {can("dispatch") && !started && ["released", "assigned"].includes(status) && (
          <Button size="sm" icon={Undo2} onClick={() => setConfirm("unrelease")}>
            Freigabe zurücknehmen
          </Button>
        )}
        {can("dispatch") && !started && !finished && (
          <Link
            href={`/disposition?date=${tour.service_date}&tour=${encodeURIComponent(tour.id)}`}
            className="inline-flex h-7 items-center gap-1.5 rounded-lg border border-line-strong px-2.5 text-xs font-medium text-fg hover:bg-surface-2"
          >
            <CalendarRange className="h-3.5 w-3.5" aria-hidden /> In Disposition bearbeiten
          </Link>
        )}
        {can("dispatch") && started && !aborted && !finished && (
          <Button
            size="sm"
            variant="primary"
            icon={Sparkles}
            busy={busy === "reopt"}
            onClick={() => propose("reopt", `tours/${tour.id}/reoptimize`)}
          >
            Neu optimieren (Vorschlag)
          </Button>
        )}
        {/* Touren werden nicht mehr abgebrochen; Ersatz nur für abgebrochene Touren aus Altdaten */}
        {can("dispatch") && aborted && (
          <Button
            size="sm"
            icon={Truck}
            busy={busy === "repl"}
            onClick={() => propose("repl", `tours/${tour.id}/replacement`)}
          >
            Ersatzfahrzeug vorschlagen
          </Button>
        )}
        {can("dispatch") && aborted && (
          <Button
            size="sm"
            icon={PlayCircle}
            busy={busy === "resume"}
            onClick={() => post("resume", `tours/${tour.id}/resume`, {}, "Tour wird fortgesetzt")}
          >
            Mit gleichem Fahrzeug fortsetzen
          </Button>
        )}
        {can("dispatch") && !started && !finished && (
          <Button size="sm" variant="ghost" icon={Ban} onClick={() => setConfirm("cancel")}>
            Stornieren
          </Button>
        )}
        {can("simulation") && principal?.workspace === "demo" && !finished && !aborted && (
          <Button
            size="sm"
            variant="ghost"
            icon={FlaskConical}
            onClick={() => setScenarioOpen(true)}
          >
            Szenario simulieren
          </Button>
        )}
      </div>

      <ConfirmDialog
        open={confirm !== null}
        title={confirm === "cancel" ? `Tour ${tour.number} stornieren?` : "Freigabe zurücknehmen?"}
        message={
          confirm === "cancel"
            ? "Die Aufträge der Tour werden wieder als offen geführt und können neu disponiert werden."
            : "Die Tour wird wieder zum Entwurf und ist für den Fahrer nicht mehr sichtbar."
        }
        confirmLabel={confirm === "cancel" ? "Stornieren" : "Zurücknehmen"}
        danger={confirm === "cancel"}
        withReason={confirm === "cancel"}
        busy={busy === "cancel" || busy === "unrelease"}
        onClose={() => setConfirm(null)}
        onConfirm={async (reason) => {
          if (confirm === "cancel")
            await post(
              "cancel",
              `tours/${tour.id}/cancel`,
              { reason: reason || null },
              "Tour storniert",
            );
          else await post("unrelease", `tours/${tour.id}/unrelease`, {}, "Freigabe zurückgenommen");
          setConfirm(null);
        }}
      />

      <Dialog
        open={proposal !== null}
        onClose={() => setProposal(null)}
        title={proposal?.title ?? "Vorschlag"}
        width="max-w-2xl"
      >
        {proposal && (
          <ProposalView
            proposal={proposal}
            onDecided={(p) => {
              setProposal(p);
              done();
            }}
          />
        )}
      </Dialog>

      <Dialog
        open={scenarioOpen}
        onClose={() => setScenarioOpen(false)}
        title={`Szenario für ${tour.number} (Simulation)`}
        footer={
          <>
            <Button onClick={() => setScenarioOpen(false)}>Abbrechen</Button>
            <Button
              variant="primary"
              busy={busy === "scenario"}
              onClick={async () => {
                const r = await post(
                  "scenario",
                  `sim/tours/${tour.id}/scenario`,
                  { kind: scenario, minutes: sc.minutes ? Number(minutes) || null : null },
                  "Szenario angewendet",
                );
                if (r) setScenarioOpen(false);
              }}
            >
              Anwenden
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          <p className="text-xs text-fg-subtle">
            Nur in der Demo: Das Ereignis wirkt ab der aktuellen Simulationszeit auf den
            verbleibenden Tourverlauf und erscheint im Control Tower. Simulierte Ereignisse sind als
            solche gekennzeichnet.
          </p>
          <Field label="Ereignis">
            {(id) => (
              <Select
                id={id}
                value={scenario}
                onChange={(e) => setScenario(e.target.value)}
                options={SCENARIOS.map(({ value, label }) => ({ value, label }))}
              />
            )}
          </Field>
          {sc.minutes && (
            <Field
              label={
                scenario === "breakdown"
                  ? "Standzeit bis zur Weiterfahrt (min)"
                  : "Zusätzliche Verzögerung (min)"
              }
            >
              {(id) => (
                <Input
                  id={id}
                  type="number"
                  min={1}
                  max={240}
                  value={minutes}
                  onChange={(e) => setMinutes(e.target.value)}
                />
              )}
            </Field>
          )}
        </div>
      </Dialog>
    </div>
  );
}
