import { isNativeApp } from "./native";
import type { Finance, FinancePeriod, Overview, TourDetail } from "./types";

/**
 * Client der TMS-Schnittstellen (/api/tms/* über den Next.js-Proxy).
 * Das Sitzungstoken wird zentral gesetzt (SessionProvider) und als Bearer-Token gesendet.
 */
let token: string | null = null;
let onUnauthorized: (() => void) | null = null;

export function setApiToken(value: string | null) {
  token = value;
}

export function setUnauthorizedHandler(handler: (() => void) | null) {
  onUnauthorized = handler;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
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
    if (response.status === 401 && token) onUnauthorized?.();
    throw new ApiError(message, response.status);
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
