import type { OptimizeRequest, OptimizeResponse } from "./types";

export interface Health {
  status: string;
  api_key_configured: boolean;
  password_required: boolean;
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: unknown };
    if (typeof payload.detail === "string") return payload.detail;
    if (Array.isArray(payload.detail)) {
      return payload.detail
        .map((d: { msg?: string; loc?: unknown[] }) => `${d.loc?.slice(1).join(".")}: ${d.msg}`)
        .join("; ");
    }
  } catch {
    /* keine JSON-Antwort */
  }
  if (response.status >= 500) {
    return "Backend nicht erreichbar. Läuft der FastAPI-Server?";
  }
  return `Fehler ${response.status}`;
}

export async function fetchHealth(): Promise<Health> {
  const response = await fetch("/api/health", { cache: "no-store" });
  if (!response.ok) throw new Error(await errorMessage(response));
  return (await response.json()) as Health;
}

/** Prüft das Zugangspasswort, ohne das Optimierungskontingent zu belasten. */
export async function checkPassword(password: string): Promise<boolean> {
  const response = await fetch("/api/auth/check", {
    method: "POST",
    headers: { "X-App-Password": password },
  });
  if (response.status === 401) return false;
  if (!response.ok) throw new Error(await errorMessage(response));
  return true;
}

/** Ruft das FastAPI-Backend über den serverseitigen Proxy /api/* auf. */
export async function optimizeRoute(
  request: OptimizeRequest,
  password?: string,
): Promise<OptimizeResponse> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (password) headers["X-App-Password"] = password;
  const response = await fetch("/api/optimize", {
    method: "POST",
    headers,
    body: JSON.stringify(request),
  });
  if (!response.ok) throw new Error(await errorMessage(response));
  return (await response.json()) as OptimizeResponse;
}
