const nf = (digits: number) =>
  new Intl.NumberFormat("de-DE", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });

const n0 = nf(0);
const n1 = nf(1);
const n2 = nf(2);

export function formatDuration(minutes: number): string {
  const total = Math.round(Math.abs(minutes));
  const h = Math.floor(total / 60);
  const m = total % 60;
  const sign = minutes < 0 && total > 0 ? "−" : "";
  return h > 0 ? `${sign}${h} h ${m} min` : `${sign}${m} min`;
}

export const formatKm = (km: number) => `${n1.format(km)} km`;
export const formatLiters = (l: number) => `${n2.format(l)} L`;
export const formatEuro = (eur: number) => `${n2.format(eur)} €`;
export const formatPercent = (p: number) => `${n1.format(p)} %`;
export const formatInt = (v: number) => n0.format(v);

/** Vorzeichenbehaftete Darstellung einer Ersparnis (positiv = Ersparnis). */
export function savingTone(value: number, epsilon = 0.005): "good" | "bad" | "neutral" {
  if (value > epsilon) return "good";
  if (value < -epsilon) return "bad";
  return "neutral";
}
