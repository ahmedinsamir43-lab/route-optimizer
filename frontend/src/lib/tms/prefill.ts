"use client";

import { useSyncExternalStore } from "react";

import type { TourRow } from "./types";

/**
 * Übergabe einer Tour an den Routenoptimierer (Modul Tourenplanung).
 * Die Daten liegen je Tour im sessionStorage; die Zielseite liest sie über ?tour=<id>.
 */
const PREFIX = "tms:optimizer-prefill:";

export interface OptimizerPrefill {
  tourId: string;
  tourNumber: string;
  startTime: string; // datetime-local
  stops: { address: string; serviceMinutes: number; windowStart?: string; windowEnd?: string }[];
}

const berlinClock = new Intl.DateTimeFormat("de-DE", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Europe/Berlin",
});

function hhmm(iso: string | null): string | undefined {
  return iso ? berlinClock.format(new Date(iso)) : undefined;
}

function pad(n: number) {
  return String(n).padStart(2, "0");
}

/** Nächster Termin mit der geplanten Abfahrtsuhrzeit (heute, sonst morgen). */
function nextStart(plannedStart: string): string {
  const [h, m] = (hhmm(plannedStart) ?? "08:00").split(":").map(Number);
  const now = new Date();
  const candidate = new Date(now);
  candidate.setHours(h ?? 8, m ?? 0, 0, 0);
  if (candidate.getTime() < now.getTime() + 10 * 60_000) candidate.setDate(candidate.getDate() + 1);
  return `${candidate.getFullYear()}-${pad(candidate.getMonth() + 1)}-${pad(candidate.getDate())}T${pad(
    candidate.getHours(),
  )}:${pad(candidate.getMinutes())}`;
}

export function storePrefill(tour: TourRow): void {
  const prefill: OptimizerPrefill = {
    tourId: tour.id,
    tourNumber: tour.number,
    startTime: nextStart(tour.planned_start),
    stops: tour.stops.map((s) => ({
      address: s.address ?? `${s.name}, ${s.city}`,
      serviceMinutes: s.service_minutes,
      windowStart: s.kind === "delivery" ? hhmm(s.window_start) : undefined,
      windowEnd: s.kind === "delivery" ? hhmm(s.window_end) : undefined,
    })),
  };
  try {
    sessionStorage.setItem(PREFIX + tour.id, JSON.stringify(prefill));
  } catch {
    /* ohne Speicher keine Übergabe; die Tourenplanung startet leer */
  }
}

const noopSubscribe = () => () => {};

export function usePrefill(tourId: string | null): OptimizerPrefill | null {
  const raw = useSyncExternalStore(
    noopSubscribe,
    () => {
      if (!tourId) return null;
      try {
        return sessionStorage.getItem(PREFIX + tourId);
      } catch {
        return null;
      }
    },
    () => null,
  );
  if (!raw) return null;
  try {
    return JSON.parse(raw) as OptimizerPrefill;
  } catch {
    return null;
  }
}
