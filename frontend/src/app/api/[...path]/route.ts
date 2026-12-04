import type { NextRequest } from "next/server";

/**
 * Serverseitiger Proxy vom Browser (/api/*) zum FastAPI-Backend.
 *
 * BACKEND_URL wird zur Laufzeit gelesen, damit dasselbe Container-Image lokal und in
 * Cloud Run läuft. Weitergereicht werden nur Inhaltstyp, Zugangspasswort und Client-IP.
 */
const ALLOWED = new Set(["health", "optimize", "auth/check", "places/autocomplete"]);
/** Lesende TMS-Schnittstellen (Präfix tms/); nur Pfadzeichen ohne Sonderzeichen. */
const TMS_PATH = /^tms\/[A-Za-z0-9_\-/]+$/;
const TIMEOUT_MS = 90_000;

function backendUrl(): string {
  return (process.env.BACKEND_URL || "http://localhost:8000").replace(/\/+$/, "");
}

async function proxy(request: NextRequest, method: "GET" | "POST"): Promise<Response> {
  const path = request.nextUrl.pathname.replace(/^\/api\//, "");
  if (!ALLOWED.has(path) && !(method === "GET" && TMS_PATH.test(path) && !path.includes(".."))) {
    return Response.json({ detail: "Nicht gefunden" }, { status: 404 });
  }

  const headers = new Headers({ Accept: "application/json" });
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  const password = request.headers.get("x-app-password");
  if (password) headers.set("X-App-Password", password);
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded) headers.set("X-Forwarded-For", forwarded);

  try {
    const query = request.nextUrl.search;
    const response = await fetch(`${backendUrl()}/api/${path}${query}`, {
      method,
      headers,
      body: method === "POST" ? await request.text() : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    const out = new Headers({
      "Content-Type": response.headers.get("content-type") ?? "application/json",
      "Cache-Control": "no-store",
    });
    const retryAfter = response.headers.get("retry-after");
    if (retryAfter) out.set("Retry-After", retryAfter);
    return new Response(await response.text(), { status: response.status, headers: out });
  } catch {
    return Response.json(
      { detail: "Backend nicht erreichbar. Läuft der FastAPI-Server (BACKEND_URL)?" },
      { status: 502 },
    );
  }
}

export function GET(request: NextRequest) {
  return proxy(request, "GET");
}

export function POST(request: NextRequest) {
  return proxy(request, "POST");
}
