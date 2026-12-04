import type { Finance, FinancePeriod, Overview, TourDetail } from "./types";

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) {
    let detail = `Fehler ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keine JSON-Antwort */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const fetchOverview = () => getJson<Overview>("/api/tms/overview");

export const fetchTour = (id: string) =>
  getJson<{ tour: TourDetail }>(`/api/tms/tours/${encodeURIComponent(id)}`).then((r) => r.tour);

export function fetchFinance(period: FinancePeriod, from?: string, to?: string) {
  const params = new URLSearchParams({ period });
  if (period === "custom" && from && to) {
    params.set("from", from);
    params.set("to", to);
  }
  return getJson<Finance>(`/api/tms/finance?${params}`);
}
