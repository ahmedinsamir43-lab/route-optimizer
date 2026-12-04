"use client";

import { useSyncExternalStore } from "react";

function subscribe(onChange: () => void) {
  const id = window.setInterval(onChange, 1000);
  return () => window.clearInterval(id);
}
const getSecond = () => Math.floor(Date.now() / 1000);

const dateFmt = new Intl.DateTimeFormat("de-DE", {
  weekday: "short",
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  timeZone: "Europe/Berlin",
});
const timeFmt = new Intl.DateTimeFormat("de-DE", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  timeZone: "Europe/Berlin",
});

/** Simulationsuhr: läuft clientseitig zwischen zwei Serverabgleichen weiter. */
export function useSimNow(simNowIso: string | undefined, syncedAt: number | null, speed = 1) {
  const second = useSyncExternalStore(subscribe, getSecond, () => 0);
  if (!simNowIso || !syncedAt || second === 0) return null;
  const elapsed = Math.max(0, second * 1000 - syncedAt) * speed;
  return new Date(new Date(simNowIso).getTime() + elapsed);
}

export function LiveClock({
  simNowIso,
  syncedAt,
  speed,
  simulated,
}: {
  simNowIso?: string;
  syncedAt: number | null;
  speed?: number;
  simulated: boolean;
}) {
  const now = useSimNow(simNowIso, syncedAt, speed);
  const real = useSyncExternalStore(subscribe, getSecond, () => 0);
  const shown = simulated ? now : real ? new Date(real * 1000) : null;
  return (
    <div
      className="hidden min-w-0 flex-col items-end leading-tight md:flex"
      title={
        simulated
          ? "Simulationszeit des Demobetriebs (läuft in Echtzeit ab 10:30 Uhr des Demotags)"
          : "Ortszeit (Europe/Berlin)"
      }
    >
      <span
        className="font-mono text-[13px] font-medium text-fg tabular-nums"
        suppressHydrationWarning
      >
        {shown ? timeFmt.format(shown) : "––:––:––"}
      </span>
      <span className="text-[11px] text-fg-subtle" suppressHydrationWarning>
        {shown ? dateFmt.format(shown) : " "}
        {simulated && " · Simulation"}
      </span>
    </div>
  );
}
