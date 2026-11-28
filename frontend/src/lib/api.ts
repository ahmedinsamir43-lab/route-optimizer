import type { OptimizeRequest, OptimizeResponse } from "./types";

/** Ruft das FastAPI-Backend über den Next.js-Rewrite /api/* auf. */
export async function optimizeRoute(request: OptimizeRequest): Promise<OptimizeResponse> {
  const response = await fetch("/api/optimize", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!response.ok) {
    let message = `Fehler ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === "string") {
        message = payload.detail;
      } else if (Array.isArray(payload.detail)) {
        message = payload.detail
          .map((d: { msg?: string; loc?: unknown[] }) => `${d.loc?.slice(1).join(".")}: ${d.msg}`)
          .join("; ");
      }
    } catch {
      if (response.status >= 500) {
        message = "Backend nicht erreichbar. Läuft der FastAPI-Server auf Port 8000?";
      }
    }
    throw new Error(message);
  }
  return (await response.json()) as OptimizeResponse;
}
