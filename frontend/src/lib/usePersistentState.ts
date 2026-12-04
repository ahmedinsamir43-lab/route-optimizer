"use client";

import { useCallback, useMemo, useSyncExternalStore } from "react";

/**
 * Lokal gespeicherte Ansichtseinstellungen (z. B. eingeklappte Seitenleiste, sichtbare KPIs).
 * Fällt ohne verfügbaren Browserspeicher auf einen Speicher im Arbeitsspeicher zurück.
 */
const listeners = new Set<() => void>();
const memory = new Map<string, string>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function readRaw(key: string): string | null {
  try {
    const value = localStorage.getItem(key);
    if (value !== null) return value;
  } catch {
    /* Speicher nicht verfügbar */
  }
  return memory.get(key) ?? null;
}

export function usePersistentState<T>(key: string, fallback: T): [T, (value: T) => void] {
  const raw = useSyncExternalStore(
    subscribe,
    () => readRaw(key),
    () => null,
  );
  const value = useMemo(() => {
    if (raw === null) return fallback;
    try {
      return JSON.parse(raw) as T;
    } catch {
      return fallback;
    }
    // fallback ist je Aufrufstelle konstant
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [raw]);
  const set = useCallback(
    (next: T) => {
      const serialized = JSON.stringify(next);
      memory.set(key, serialized);
      try {
        localStorage.setItem(key, serialized);
      } catch {
        /* nur im Arbeitsspeicher */
      }
      listeners.forEach((l) => l());
    },
    [key],
  );
  return [value, set];
}
