"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { ApiError, api, setApiToken, setUnauthorizedHandler } from "./api";

export type Role = "admin" | "dispatcher" | "controlling" | "driver" | "viewer";
export type Permission =
  | "read"
  | "finance"
  | "orders"
  | "dispatch"
  | "masterdata"
  | "customers"
  | "incidents"
  | "simulation"
  | "settings"
  | "users"
  | "audit"
  | "driver_app";

export interface Principal {
  workspace: "demo" | "live";
  role: Role;
  role_label: string;
  name: string;
  user_id: string | null;
  driver_id: string | null;
  sid: string | null;
  permissions: Permission[];
}

interface Stored {
  token: string;
  principal: Principal;
  /** Anmeldeweg: Demo, Kopplungscode der Disposition oder Benutzerkonto */
  via?: "demo" | "pair" | "login";
}

interface SessionApi {
  session: Stored | null;
  principal: Principal | null;
  ready: boolean;
  error: string | null;
  can: (permission: Permission) => boolean;
  loginDemo: (role: Role, driverId?: string) => Promise<Principal>;
  /** Kopplungscode der Disposition einlösen (Fahrergerät). */
  redeemCode: (code: string) => Promise<Principal>;
  loginLive: (email: string, password: string) => Promise<Principal>;
  /** Abmelden; Ziel standardmäßig die Anmeldeseite. */
  logout: (to?: string) => void;
  /** Hinweis nach beendeter Gerätekopplung (z. B. durch die Disposition entkoppelt) */
  notice: string | null;
  retry: () => void;
}

const KEY = "tms:session";
const SID_KEY = "tms:demo-sid";
const SessionContext = createContext<SessionApi | null>(null);

function read<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* Speicher nicht verfügbar: Sitzung nur im Arbeitsspeicher */
  }
}

/** Endet mit diesem Fehler die Kopplung des Geräts (statt einer erneuten Demo-Anmeldung)? */
function endsPairing(stored: Stored, err: unknown): boolean {
  if (err instanceof ApiError && err.reason === "device-unpaired") return true;
  return stored.via === "pair" && err instanceof ApiError && err.status === 401;
}

function pairingEnded(err: unknown): string {
  if (err instanceof ApiError && err.reason === "device-unpaired") return err.message;
  return "Die Kopplung ist abgelaufen. Bitte das Gerät neu mit der Disposition koppeln.";
}

/** Öffentliche Seiten ohne automatische Demo-Anmeldung. */
const PUBLIC = ["/anmelden", "/fahrer-app"];

/**
 * Sitzung: Demo (ohne Passwort, eigene Sandbox) oder Betrieb (E-Mail und Passwort).
 * Ohne gespeicherte Sitzung wird automatisch eine Demo-Sitzung als Disponent eröffnet.
 */
export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<Stored | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const pathname = usePathname();
  const router = useRouter();
  const started = useRef(false);

  const apply = useCallback((next: Stored | null) => {
    setApiToken(next?.token ?? null);
    write(KEY, next);
    if (next?.principal.sid) write(SID_KEY, next.principal.sid);
    setSession(next);
  }, []);

  const loginDemo = useCallback(
    async (role: Role, driverId?: string) => {
      const sid = read<string>(SID_KEY);
      const res = await api<Stored>("POST", "auth/demo", {
        role,
        sid: sid ?? undefined,
        driver_id: driverId,
      });
      apply({ ...res, via: "demo" });
      setError(null);
      return res.principal;
    },
    [apply],
  );

  const loginLive = useCallback(
    async (email: string, password: string) => {
      const res = await api<Stored>("POST", "auth/login", { email, password });
      apply({ ...res, via: "login" });
      setError(null);
      return res.principal;
    },
    [apply],
  );

  const redeemCode = useCallback(
    async (code: string) => {
      const res = await api<Stored>("POST", "auth/pair/redeem", { code });
      apply({ ...res, via: "pair" });
      setError(null);
      setNotice(null);
      return res.principal;
    },
    [apply],
  );

  const logout = useCallback(
    (to = "/anmelden") => {
      const current = read<Stored>(KEY);
      if (current?.via === "pair") {
        // gekoppeltes Gerät: Kopplung freigeben, damit es mit einem anderen Fahrer koppeln kann
        void api("POST", "driver/device/release", {}).catch(() => undefined);
      }
      apply(null);
      router.push(to);
    },
    [apply, router],
  );

  // Start: gespeicherte Sitzung prüfen bzw. Demo-Sitzung eröffnen
  useEffect(() => {
    if (started.current && attempt === 0) return;
    started.current = true;
    let cancelled = false;
    const stored = read<Stored>(KEY);
    const run = async () => {
      if (stored) {
        setApiToken(stored.token);
        try {
          await api("GET", "auth/me");
          if (!cancelled) setSession(stored);
          return;
        } catch (e) {
          setApiToken(null);
          if (endsPairing(stored, e)) {
            // gekoppeltes Gerät: nicht still als Demo-Fahrer weitermachen, sondern neu koppeln
            write(KEY, null);
            write(SID_KEY, null);
            if (!cancelled) setNotice(pairingEnded(e));
            return;
          }
          if (stored.principal.workspace === "demo") {
            await loginDemo(stored.principal.role, stored.principal.driver_id ?? undefined);
            return;
          }
          write(KEY, null);
          if (!cancelled) router.push("/anmelden");
          return;
        }
      }
      if (!PUBLIC.some((p) => pathname === p || pathname.startsWith(`${p}/`)))
        await loginDemo("dispatcher");
    };
    run()
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setReady(true);
      });
    return () => {
      cancelled = true;
    };
    // nur beim Start bzw. auf ausdrücklichen Wiederholungsversuch
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt]);

  // Abgelaufene Sitzung: Demo neu eröffnen, Betrieb zur Anmeldung
  useEffect(() => {
    setUnauthorizedHandler((err) => {
      const current = read<Stored>(KEY);
      if (current && endsPairing(current, err)) {
        apply(null);
        write(SID_KEY, null);
        setNotice(pairingEnded(err));
        router.push("/fahrer-app");
      } else if (current?.principal.workspace === "demo") {
        void loginDemo(current.principal.role, current.principal.driver_id ?? undefined);
      } else {
        apply(null);
        router.push("/anmelden");
      }
    });
    return () => setUnauthorizedHandler(null);
  }, [apply, loginDemo, router]);

  const value = useMemo<SessionApi>(
    () => ({
      session,
      principal: session?.principal ?? null,
      ready,
      error,
      can: (p) => session?.principal.permissions.includes(p) ?? false,
      loginDemo,
      loginLive,
      redeemCode,
      logout,
      notice,
      retry: () => setAttempt((a) => a + 1),
    }),
    [session, ready, error, loginDemo, loginLive, redeemCode, logout, notice],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionApi {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession außerhalb von SessionProvider");
  return ctx;
}

export const ROLE_OPTIONS: { value: Role; label: string; hint: string }[] = [
  { value: "dispatcher", label: "Disponent", hint: "Aufträge, Disposition, Control Tower" },
  { value: "admin", label: "Administrator", hint: "Alle Rechte inkl. Benutzer und Einstellungen" },
  { value: "controlling", label: "Controlling", hint: "Kennzahlen, Finanzen, Kunden, Protokoll" },
  { value: "driver", label: "Fahrer", hint: "Nur Fahrer-App" },
  { value: "viewer", label: "Lesezugriff", hint: "Alle Ansichten ohne Änderungen" },
];
