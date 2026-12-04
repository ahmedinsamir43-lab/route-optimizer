"use client";

import { useSyncExternalStore } from "react";

import { ApiError, api } from "./api";
import type { DriverTour } from "./types";

/**
 * Offline-Puffer der Fahrer-App.
 *
 * Jede Rückmeldung (Tourstart, Ankunft, Zustellung, Tätigkeit, Position) wird zuerst lokal
 * gespeichert (localStorage) und dann in Eingangsreihenfolge gesendet. Bei fehlender
 * Verbindung bleibt sie im Puffer und wird automatisch nachgesendet, sobald das Netz wieder
 * verfügbar ist. Der Zeitstempel des Geräts wird mitgesendet; der Server übernimmt ihn im
 * Betrieb (begrenzt auf 24 h) als Ereigniszeit. Bis zur Bestätigung zeigt die App den
 * erwarteten Zustand an (optimistische Darstellung).
 */

export type PendingOp =
  | { type: "start"; tourId: string }
  | { type: "arrive"; tourId: string; stopId: string }
  | { type: "complete"; tourId: string; stopId: string; pod?: string | null }
  | { type: "fail"; tourId: string; stopId: string; reason: string }
  | { type: "activity"; tourId: string; activity: string }
  | { type: "duty"; activity: string }
  | { type: "incident"; tourId: string; kind: string };

export interface PositionPoint {
  lat: number;
  lng: number;
  accuracy_m: number | null;
  at: string;
}

export type OutboxItem =
  | {
      id: string;
      kind: "action";
      path: string;
      body: Record<string, unknown>;
      label: string;
      op: PendingOp;
      created: string;
      attempts: number;
    }
  | {
      id: string;
      kind: "positions";
      tourId: string;
      path: string;
      source: string;
      points: PositionPoint[];
      created: string;
      attempts: number;
    };

export interface Rejected {
  label: string;
  message: string;
  at: string;
}

interface State {
  items: OutboxItem[];
  online: boolean;
  syncing: boolean;
  lastSync: string | null;
  rejected: Rejected[];
}

const MAX_POINTS_PER_ITEM = 400;
const MAX_POINTS_TOTAL = 2_400; // ≈ 20 h bei einer Position je 30 s
const MAX_ATTEMPTS_SERVER_ERROR = 6;
const RETRY_MS = 15_000;

let scope: string | null = null;
let state: State = { items: [], online: true, syncing: false, lastSync: null, rejected: [] };
const listeners = new Set<() => void>();
let flushing: Promise<void> | null = null;
let inFlight: string | null = null;
let timer: number | null = null;
let attached = false;

function key() {
  return scope ? `tms-outbox:${scope}` : null;
}

function persist() {
  const k = key();
  if (!k) return;
  try {
    localStorage.setItem(k, JSON.stringify(state.items));
  } catch {
    /* Speicher voll oder gesperrt: Puffer bleibt im Arbeitsspeicher */
  }
}

function set(patch: Partial<State>) {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

function uid() {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function isTransient(e: unknown, attempts: number) {
  if (!(e instanceof ApiError)) return true;
  if (e.status === 0 || e.status === 401 || e.status === 408 || e.status === 429) return true;
  return e.status >= 500 && attempts < MAX_ATTEMPTS_SERVER_ERROR;
}

function schedule() {
  if (timer !== null || typeof window === "undefined") return;
  timer = window.setTimeout(() => {
    timer = null;
    void flush();
  }, RETRY_MS);
}

function attach() {
  if (attached || typeof window === "undefined") return;
  attached = true;
  window.addEventListener("online", () => {
    set({ online: true });
    void flush();
  });
  window.addEventListener("offline", () => set({ online: false }));
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void flush();
  });
}

/** Puffer an Arbeitsbereich und Fahrer binden (lädt gespeicherte Meldungen). */
export function configureOutbox(next: string | null) {
  if (next === scope) return;
  scope = next;
  let items: OutboxItem[] = [];
  const k = key();
  if (k) {
    try {
      items = JSON.parse(localStorage.getItem(k) ?? "[]") as OutboxItem[];
    } catch {
      items = [];
    }
  }
  set({ items, rejected: [] });
  attach();
  if (items.length) void flush();
}

export function flush(): Promise<void> {
  if (flushing) return flushing;
  flushing = (async () => {
    set({ syncing: true });
    while (state.items.length) {
      const item = state.items[0];
      inFlight = item.id;
      try {
        if (item.kind === "positions") {
          await api("POST", item.path, { points: item.points, source: item.source });
        } else {
          await api("POST", item.path, item.body);
        }
        set({ items: state.items.slice(1), online: true, lastSync: new Date().toISOString() });
        persist();
      } catch (e) {
        const attempts = item.attempts + 1;
        if (isTransient(e, attempts)) {
          const offline = !(e instanceof ApiError) || e.status === 0;
          set({ items: [{ ...item, attempts }, ...state.items.slice(1)], online: !offline });
          persist();
          schedule();
          break;
        }
        // Vom Server abgelehnt (z. B. bereits erledigt): verwerfen und anzeigen
        const label = item.kind === "positions" ? "Positionsmeldungen" : item.label;
        set({
          items: state.items.slice(1),
          rejected: [
            ...state.rejected.slice(-4),
            {
              label,
              message: e instanceof Error ? e.message : String(e),
              at: new Date().toISOString(),
            },
          ],
        });
        persist();
      }
    }
    set({ syncing: false });
  })().finally(() => {
    inFlight = null;
    flushing = null;
  });
  return flushing;
}

export type SubmitResult =
  { status: "sent" } | { status: "queued" } | { status: "rejected"; message: string };

/** Rückmeldung puffern und sofort senden. */
export async function submit(
  path: string,
  body: Record<string, unknown>,
  op: PendingOp,
  label: string,
): Promise<SubmitResult> {
  const created = new Date().toISOString();
  const item: OutboxItem = {
    id: uid(),
    kind: "action",
    path,
    body: { ...body, at: created },
    op,
    label,
    created,
    attempts: 0,
  };
  const before = state.rejected.length;
  set({ items: [...state.items, item] });
  persist();
  await flush();
  if (state.items.some((i) => i.id === item.id)) return { status: "queued" };
  const rejected = state.rejected.slice(before).find((r) => r.label === label);
  return rejected ? { status: "rejected", message: rejected.message } : { status: "sent" };
}

/** Position puffern (aufeinanderfolgende Positionen einer Tour werden gebündelt). */
export function queuePosition(
  tourId: string,
  path: string,
  point: PositionPoint,
  source: string,
): void {
  const items = [...state.items];
  const last = items[items.length - 1];
  if (
    last &&
    last.kind === "positions" &&
    last.tourId === tourId &&
    last.source === source &&
    last.points.length < MAX_POINTS_PER_ITEM &&
    last.id !== inFlight // gerade gesendetes Element nicht verändern
  ) {
    items[items.length - 1] = { ...last, points: [...last.points, point] };
  } else {
    items.push({
      id: uid(),
      kind: "positions",
      tourId,
      path,
      source,
      points: [point],
      created: point.at,
      attempts: 0,
    });
  }
  // Begrenzung: bei sehr langem Funkloch jede zweite ältere Position verwerfen
  let total = items.reduce((n, i) => n + (i.kind === "positions" ? i.points.length : 0), 0);
  for (let k = 0; total > MAX_POINTS_TOTAL && k < items.length; k++) {
    const it = items[k];
    if (it.kind !== "positions" || it.points.length < 4) continue;
    const thinned = it.points.filter((_, idx) => idx % 2 === 0);
    total -= it.points.length - thinned.length;
    items[k] = { ...it, points: thinned };
  }
  set({ items });
  persist();
  void flush();
}

export function clearRejected() {
  set({ rejected: [] });
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const serverState: State = {
  items: [],
  online: true,
  syncing: false,
  lastSync: null,
  rejected: [],
};

export function useOutbox(): State {
  return useSyncExternalStore(
    subscribe,
    () => state,
    () => serverState,
  );
}

/** Noch nicht bestätigte Rückmeldungen auf die zuletzt geladenen Touren anwenden. */
export function applyPending(tours: DriverTour[], items: OutboxItem[]): DriverTour[] {
  const ops = items.filter((i) => i.kind === "action").map((i) => ({ op: i.op, at: i.created }));
  if (!ops.length) return tours;
  return tours.map((tour) => {
    const mine = ops.filter((o) => "tourId" in o.op && o.op.tourId === tour.id);
    if (!mine.length) return tour;
    const t: DriverTour = { ...tour, stops: tour.stops.map((s) => ({ ...s })) };
    for (const { op, at } of mine) {
      const stop = "stopId" in op ? t.stops.find((s) => s.id === op.stopId) : undefined;
      switch (op.type) {
        case "start":
          if (!t.started_at) {
            t.started_at = at;
            t.status = "in_progress";
            t.phase = "in_progress";
            if (t.stops[0]) {
              t.stops[0].exec_status = "arrived";
              t.stops[0].actual_arrival = at;
            }
          }
          break;
        case "arrive":
          if (stop && stop.exec_status === "open") {
            stop.exec_status = "arrived";
            stop.actual_arrival = at;
          }
          break;
        case "complete":
          if (stop && !["done", "failed", "transferred"].includes(stop.exec_status)) {
            stop.exec_status = "done";
            stop.actual_arrival = stop.actual_arrival ?? at;
            stop.actual_departure = at;
            stop.pod_name = op.pod ?? null;
            if (stop.kind === "depot_end") t.status = "completed";
          }
          break;
        case "fail":
          if (stop && !["done", "failed", "transferred"].includes(stop.exec_status)) {
            stop.exec_status = "failed";
            stop.actual_departure = at;
            stop.exec_note = op.reason;
          }
          break;
        case "activity":
          t.activity = op.activity;
          break;
        default:
          break;
      }
    }
    return t;
  });
}

/** Zuletzt gewählte, noch nicht bestätigte Tätigkeit (Lenk-/Ruhezeitanzeige). */
export function pendingDuty(items: OutboxItem[]): { activity: string; at: string } | null {
  for (let k = items.length - 1; k >= 0; k--) {
    const i = items[k];
    if (i.kind === "action" && i.op.type === "duty")
      return { activity: i.op.activity, at: i.created };
  }
  return null;
}
