"use client";

import { CheckCircle2, AlertTriangle, X } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { api } from "./api";
import { useSession } from "./session";

// --------------------------------------------------------------------------- Meldungen

interface Toast {
  id: number;
  tone: "good" | "bad";
  text: string;
}

const ToastContext = createContext<((tone: Toast["tone"], text: string) => void) | null>(null);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const seq = useRef(0);
  const push = useCallback((tone: Toast["tone"], text: string) => {
    const id = ++seq.current;
    setToasts((list) => [...list.slice(-3), { id, tone, text }]);
    window.setTimeout(
      () => setToasts((list) => list.filter((t) => t.id !== id)),
      tone === "bad" ? 8000 : 4000,
    );
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed right-4 bottom-4 z-[1500] flex w-[min(92vw,380px)] flex-col gap-2"
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.tone === "bad" ? "alert" : "status"}
            className={`pointer-events-auto flex items-start gap-2.5 rounded-xl border bg-surface px-3.5 py-3 text-sm shadow-2xl ${
              t.tone === "bad" ? "border-bad/40" : "border-good-line"
            }`}
          >
            {t.tone === "bad" ? (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-bad-text" aria-hidden />
            ) : (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-good-text" aria-hidden />
            )}
            <span className="min-w-0 flex-1 text-fg">{t.text}</span>
            <button
              type="button"
              aria-label="Meldung schließen"
              onClick={() => setToasts((list) => list.filter((x) => x.id !== t.id))}
              className="rounded p-0.5 text-fg-subtle hover:text-fg"
            >
              <X className="h-3.5 w-3.5" aria-hidden />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast außerhalb von ToastProvider");
  return ctx;
}

// --------------------------------------------------------------------------- Daten laden

export interface Resource<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
}

/**
 * Lädt eine TMS-Ressource (GET) nach erfolgreicher Anmeldung; optional mit Intervall.
 * ``path = null`` lädt nichts (z. B. fehlende Berechtigung).
 */
export function useResource<T>(path: string | null, intervalMs = 0): Resource<T> {
  const { session } = useSession();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [loadedPath, setLoadedPath] = useState<string | null>(null);
  const token = session?.token;

  useEffect(() => {
    if (!path || !token) return;
    let cancelled = false;
    const load = () =>
      api<T>("GET", path)
        .then((d) => {
          if (cancelled) return;
          setData(d);
          setError(null);
          setLoadedPath(path);
        })
        .catch((e: unknown) => {
          if (!cancelled) setError(e instanceof Error ? e.message : String(e));
        });
    void load();
    const id = intervalMs ? window.setInterval(load, intervalMs) : 0;
    return () => {
      cancelled = true;
      if (id) window.clearInterval(id);
    };
  }, [path, token, tick, intervalMs]);

  const reload = useCallback(() => setTick((v) => v + 1), []);
  const current = loadedPath === path ? data : null;
  return { data: current, error, loading: current === null && error === null, reload };
}

export interface CachedResource<T> extends Resource<T> {
  /** Zeitpunkt der angezeigten Daten (ISO) */
  updatedAt: string | null;
  /** Daten stammen aus dem Gerätespeicher bzw. die letzte Aktualisierung ist fehlgeschlagen */
  stale: boolean;
}

function readCache<T>(key: string | null): { at: string; data: T } | null {
  if (!key || typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as { at: string; data: T }) : null;
  } catch {
    return null;
  }
}

/**
 * Wie ``useResource``, zusätzlich mit Zwischenspeicher im Gerät (Fahrer-App): Bei
 * fehlender Verbindung bleiben die zuletzt geladenen Daten sichtbar.
 */
export function useCachedResource<T>(
  path: string | null,
  intervalMs: number,
  cacheKey: string | null,
): CachedResource<T> {
  const { session } = useSession();
  const token = session?.token;
  const [loaded, setLoaded] = useState<{ path: string; data: T; at: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const cached = useMemo(() => readCache<T>(cacheKey), [cacheKey]);

  useEffect(() => {
    if (!path || !token) return;
    let cancelled = false;
    const load = () =>
      api<T>("GET", path)
        .then((d) => {
          if (cancelled) return;
          const at = new Date().toISOString();
          setLoaded({ path, data: d, at });
          setError(null);
          if (cacheKey) {
            try {
              localStorage.setItem(cacheKey, JSON.stringify({ at, data: d }));
            } catch {
              /* Speicher nicht verfügbar */
            }
          }
        })
        .catch((e: unknown) => {
          if (!cancelled) setError(e instanceof Error ? e.message : String(e));
        });
    void load();
    const id = intervalMs ? window.setInterval(load, intervalMs) : 0;
    return () => {
      cancelled = true;
      if (id) window.clearInterval(id);
    };
  }, [path, token, tick, intervalMs, cacheKey]);

  const reload = useCallback(() => setTick((v) => v + 1), []);
  const fresh = loaded && loaded.path === path ? loaded : null;
  const data = fresh?.data ?? (path ? (cached?.data ?? null) : null);
  const updatedAt = fresh?.at ?? (path ? (cached?.at ?? null) : null);
  return {
    data,
    error,
    loading: data === null && error === null,
    reload,
    updatedAt,
    stale: data !== null && (fresh === null || error !== null),
  };
}

/**
 * Schreibende Aktion mit Ladezustand und Rückmeldung (Erfolg/Fehler als Meldung).
 */
export function useAction() {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(
    async <T,>(key: string, fn: () => Promise<T>, success?: string | ((r: T) => string)) => {
      setBusy(key);
      try {
        const result = await fn();
        if (success) toast("good", typeof success === "function" ? success(result) : success);
        return result;
      } catch (e) {
        toast("bad", e instanceof Error ? e.message : String(e));
        return undefined;
      } finally {
        setBusy(null);
      }
    },
    [toast],
  );
  return useMemo(() => ({ busy, run }), [busy, run]);
}
