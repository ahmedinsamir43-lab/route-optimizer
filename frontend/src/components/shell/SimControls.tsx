"use client";

import { Clock, FastForward, Pause, Play, RotateCcw } from "lucide-react";
import { useState } from "react";

import { Button, ConfirmDialog, Input } from "@/components/ui/Form";
import { Popover } from "@/components/ui/Overlay";
import { api } from "@/lib/tms/api";
import { useTms } from "@/lib/tms/data";
import { useAction } from "@/lib/tms/hooks";
import { useSession } from "@/lib/tms/session";
import { LiveClock } from "./LiveClock";

const SPEEDS = [1, 5, 15, 60];

/**
 * Uhr mit Simulationssteuerung (nur Demo): Start/Pause, Zeitraffer, Zeitsprung,
 * Zurücksetzen der eigenen Sandbox. Im Betrieb läuft die Echtzeituhr ohne Steuerung.
 */
export function SimControls() {
  const { overview, updatedAt, refresh } = useTms();
  const { can } = useSession();
  const { busy, run } = useAction();
  const [open, setOpen] = useState(false);
  const [time, setTime] = useState("");
  const [confirmReset, setConfirmReset] = useState(false);
  const meta = overview?.meta;
  const steerable = Boolean(meta?.clock.controllable);
  const controllable = steerable && can("simulation");
  // Echtzeit-Demo: Uhr nicht steuerbar, Zurücksetzen der eigenen Sandbox bleibt möglich
  const resettable = meta?.source === "demo" && can("simulation");

  const control = (body: Record<string, unknown>, msg: string) =>
    run(
      String(body.action),
      async () => {
        await api("POST", "sim", body);
        refresh();
      },
      msg,
    );

  const clock = (
    <LiveClock
      simNowIso={meta?.now}
      syncedAt={updatedAt}
      speed={meta?.clock.running ? meta.clock.speed : 0}
      simulated={steerable}
      label={meta?.source === "demo" ? (steerable ? "Simulation" : "Echtzeit") : undefined}
    />
  );
  if (!meta || !(controllable || resettable)) return clock;

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-label={controllable ? "Simulationssteuerung öffnen" : "Demo-Einstellungen öffnen"}
        className="flex items-center gap-2 rounded-xl px-2 py-1 hover:bg-surface-2"
      >
        {clock}
        <span
          className={`hidden h-2 w-2 rounded-full md:block ${meta.clock.running ? "bg-good" : "bg-warn"}`}
          title={meta.clock.running ? "Uhr läuft" : "Uhr angehalten"}
        />
      </button>
      <Popover open={open} onClose={() => setOpen(false)} className="w-80">
        <div className="border-b border-line px-4 py-3">
          <p className="text-sm font-semibold text-fg">
            {controllable ? "Simulation (eigene Sandbox)" : "Demo (eigene Sandbox)"}
          </p>
          <p className="text-xs text-fg-subtle">
            Steuert nur Ihre Demositzung. Simulierte Werte sind als „Demo“ gekennzeichnet.
          </p>
        </div>
        {!controllable ? (
          <div className="flex flex-col gap-3 px-4 py-3">
            <p className="text-xs text-fg-muted">
              Die Demo läuft in Echtzeit: Touren sind im Schichtbetrieb rund um die Uhr unterwegs,
              ihre Positionen werden simuliert, bis ein gekoppeltes Fahrergerät übernimmt.
            </p>
            <Button
              icon={RotateCcw}
              size="sm"
              variant="ghost"
              onClick={() => setConfirmReset(true)}
            >
              Demodaten zurücksetzen
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-3 px-4 py-3">
            <div className="flex items-center gap-2">
              {meta.clock.running ? (
                <Button
                  icon={Pause}
                  size="sm"
                  busy={busy === "pause"}
                  onClick={() => control({ action: "pause" }, "Simulation angehalten")}
                >
                  Anhalten
                </Button>
              ) : (
                <Button
                  icon={Play}
                  size="sm"
                  variant="primary"
                  busy={busy === "start"}
                  onClick={() => control({ action: "start" }, "Simulation läuft")}
                >
                  Starten
                </Button>
              )}
              <span className="text-xs text-fg-subtle">
                Faktor {meta.clock.speed}× {meta.clock.running ? "" : "(angehalten)"}
              </span>
            </div>
            <div>
              <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-fg-muted">
                <FastForward className="h-3.5 w-3.5" aria-hidden /> Zeitraffer
              </p>
              <div className="flex gap-1.5">
                {SPEEDS.map((sp) => (
                  <Button
                    key={sp}
                    size="sm"
                    variant={meta.clock.speed === sp ? "primary" : "secondary"}
                    onClick={() => control({ action: "speed", speed: sp }, `Zeitraffer ${sp}×`)}
                  >
                    {sp}×
                  </Button>
                ))}
              </div>
            </div>
            <form
              className="flex items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (time) void control({ action: "time", time }, `Uhr auf ${time} gestellt`);
              }}
            >
              <label className="flex flex-1 flex-col gap-1 text-xs font-medium text-fg-muted">
                <span className="flex items-center gap-1.5">
                  <Clock className="h-3.5 w-3.5" aria-hidden /> Zeitsprung (nur vorwärts)
                </span>
                <Input type="time" value={time} onChange={(e) => setTime(e.target.value)} />
              </label>
              <Button type="submit" size="md" busy={busy === "time"} disabled={!time}>
                Springen
              </Button>
            </form>
            <Button
              icon={RotateCcw}
              size="sm"
              variant="ghost"
              onClick={() => setConfirmReset(true)}
            >
              Demodaten zurücksetzen
            </Button>
          </div>
        )}
      </Popover>
      <ConfirmDialog
        open={confirmReset}
        title="Demodaten zurücksetzen?"
        message="Alle Änderungen in Ihrer Demositzung (Aufträge, Touren, Stammdaten) werden verworfen und der Ausgangsstand des Demotags wiederhergestellt."
        confirmLabel="Zurücksetzen"
        danger
        busy={busy === "reset"}
        onClose={() => setConfirmReset(false)}
        onConfirm={async () => {
          await control({ action: "reset" }, "Demodaten zurückgesetzt");
          setConfirmReset(false);
          setOpen(false);
        }}
      />
    </div>
  );
}
