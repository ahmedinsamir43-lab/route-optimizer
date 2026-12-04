"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

import { fetchHealth, type Health } from "@/lib/api";
import { fetchOverview } from "./api";
import { useSession } from "./session";
import type { Overview } from "./types";

const OVERVIEW_INTERVAL_MS = 15_000;
const HEALTH_INTERVAL_MS = 60_000;

interface TmsData {
  overview: Overview | null;
  error: string | null;
  loading: boolean;
  updatedAt: number | null;
  health: Health | null;
  healthError: string | null;
  refresh: () => void;
}

const TmsContext = createContext<TmsData | null>(null);

/**
 * Gemeinsame Datenbasis aller Module: Übersicht (Touren, Fahrzeuge, Fahrer, Kennzahlen,
 * Ereignisse) wird zentral geladen und alle 15 s aktualisiert. Die Abfragen betreffen nur
 * das eigene Backend und lösen keine kostenpflichtigen Anbieterabfragen aus.
 */
export function TmsDataProvider({ children }: { children: React.ReactNode }) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const inFlight = useRef(false);
  const { session } = useSession();
  const token = session?.token;
  const canRead = session?.principal.permissions.includes("read") ?? false;

  useEffect(() => {
    if (!token || !canRead) return;
    let cancelled = false;
    const load = () => {
      if (inFlight.current) return;
      inFlight.current = true;
      fetchOverview()
        .then((data) => {
          if (cancelled) return;
          setOverview(data);
          setError(null);
          setUpdatedAt(Date.now());
        })
        .catch((err: unknown) => {
          if (!cancelled) setError(err instanceof Error ? err.message : String(err));
        })
        .finally(() => {
          inFlight.current = false;
        });
    };
    load();
    const id = window.setInterval(load, OVERVIEW_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [tick, token, canRead]);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      fetchHealth()
        .then((h) => {
          if (cancelled) return;
          setHealth(h);
          setHealthError(null);
        })
        .catch((err: unknown) => {
          if (!cancelled) setHealthError(err instanceof Error ? err.message : String(err));
        });
    load();
    const id = window.setInterval(load, HEALTH_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  const refresh = useCallback(() => setTick((v) => v + 1), []);

  return (
    <TmsContext.Provider
      value={{
        overview,
        error,
        loading: overview === null && error === null,
        updatedAt,
        health,
        healthError,
        refresh,
      }}
    >
      {children}
    </TmsContext.Provider>
  );
}

export function useTms(): TmsData {
  const ctx = useContext(TmsContext);
  if (!ctx) throw new Error("useTms außerhalb von TmsDataProvider");
  return ctx;
}
