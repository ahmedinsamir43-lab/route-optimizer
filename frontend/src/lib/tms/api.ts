import { isNativeApp } from "./native";
import type { Finance, FinancePeriod, Overview, TourDetail } from "./types";

/**
 * Client der TMS-Schnittstellen (/api/tms/* über den Next.js-Proxy).
 * Das Sitzungstoken wird zentral gesetzt (SessionProvider) und als Bearer-Token gesendet.
 */
let token: string | null = null;
let onUnauthorized: ((error: ApiError) => void) | null = null;

export function setApiToken(value: string | null) {
  token = value;
}

export function setUnauthorizedHandler(handler: ((error: ApiError) => void) | null) {
  onUnauthorized = handler;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** Grund laut Backend (z. B. „device-unpaired“: Gerät wurde entkoppelt) */
    readonly reason: string | null = null,
  ) {
    super(message);
  }
}

const DEVICE_KEY = "tms:device-id";
let device: string | null = null;

/**
 * Zufällige Kennung dieses Geräts (lokal gespeichert, kein Hardwaremerkmal). Das Backend
 * koppelt damit je Gerät höchstens einen Fahrer.
 */
export function deviceId(): string {
  if (device) return device;
  try {
    device = localStorage.getItem(DEVICE_KEY);
  } catch {
    /* Speicher nicht verfügbar */
  }
  if (!device || !/^[A-Za-z0-9_-]{8,64}$/.test(device)) {
    device =
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `d-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
    try {
      localStorage.setItem(DEVICE_KEY, device);
    } catch {
      /* Kennung gilt dann nur bis zum Neuladen */
    }
  }
  return device;
}

function describe(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // Validierungsfehler (FastAPI/Pydantic): Feld und Meldung
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = (d.loc ?? []).filter((x) => x !== "body").join(".");
        return field ? `${field}: ${d.msg}` : (d.msg ?? "ungültig");
      })
      .join("; ");
  }
  return `Fehler ${status}`;
}

export async function api<T>(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    // Geräteart für den Verbindungsstatus in der Disposition
    "X-TMS-Client": isNativeApp() ? "android-app" : "browser",
    "X-TMS-Device": deviceId(),
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`/api/tms/${path.replace(/^\//, "")}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Keine Verbindung zum Server", 0);
  }
  if (!response.ok) {
    let message = `Fehler ${response.status}`;
    try {
      const data = (await response.json()) as { detail?: unknown };
      message = describe(data.detail, response.status);
    } catch {
      /* keine JSON-Antwort */
    }
    const error = new ApiError(message, response.status, response.headers.get("x-tms-reason"));
    if (response.status === 401 && token) onUnauthorized?.(error);
    throw error;
  }
  return (await response.json()) as T;
}

export const get = <T>(path: string) => api<T>("GET", path);
export const post = <T>(path: string, body: unknown = {}) => api<T>("POST", path, body);

export const fetchOverview = () => get<Overview>("overview");

export const fetchTour = (id: string) =>
  get<{ tour: TourDetail }>(`tours/${encodeURIComponent(id)}`).then((r) => r.tour);

export function fetchFinance(period: FinancePeriod, from?: string, to?: string) {
  const params = new URLSearchParams({ period });
  if (period === "custom" && from && to) {
    params.set("from", from);
    params.set("to", to);
  }
  return get<Finance>(`finance?${params}`);
}

export const enc = encodeURIComponent;
