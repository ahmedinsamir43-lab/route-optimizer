import { formatClock } from "@/lib/format";
import type { Tone } from "@/lib/tms/status";

const de0 = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 });
const de1 = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const de2 = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const eur0 = new Intl.NumberFormat("de-DE", {
  style: "currency",
  currency: "EUR",
  maximumFractionDigits: 0,
});
const dateTimeFmt = new Intl.DateTimeFormat("de-DE", {
  timeZone: "Europe/Berlin",
  weekday: "short",
  day: "2-digit",
  month: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
});
const eur2 = new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" });

export const fmt = {
  int: (v: number) => de0.format(v),
  one: (v: number) => de1.format(v),
  two: (v: number) => de2.format(v),
  eur: (v: number) => eur0.format(v),
  eurExact: (v: number) => eur2.format(v),
  km: (v: number) => `${de0.format(v)} km`,
  pct: (v: number) => `${de1.format(v)} %`,
  clock: (iso: string | null | undefined) => (iso ? formatClock(iso) : "–"),
  /** Datum und Uhrzeit, z. B. „Do., 03.12. 15:30“ (Zeitzone Europe/Berlin). */
  dateTime: (iso: string | null | undefined) =>
    iso ? dateTimeFmt.format(new Date(iso)).replace(/,\s(\d\d:\d\d)$/, " $1") : "–",
  minutes: (m: number) => {
    const total = Math.max(0, Math.round(m));
    const h = Math.floor(total / 60);
    const rest = total % 60;
    return h ? `${h} h ${String(rest).padStart(2, "0")} min` : `${rest} min`;
  },
  /** Abweichung mit Vorzeichen, z. B. „+1 h 05 min“, „−3 min“, „±0 min“. */
  delta: (m: number) => {
    const r = Math.round(m);
    if (r === 0) return "±0 min";
    return `${r > 0 ? "+" : "−"}${fmt.minutes(Math.abs(r))}`;
  },
  /** Betrag mit Vorzeichen in Euro, z. B. „+12,40 €“. */
  eurDelta: (v: number) =>
    `${v >= 0.005 ? "+" : v <= -0.005 ? "−" : "±"}${eur2.format(Math.abs(v))}`,
};

/** Ampelton einer Abweichung gegenüber der Planankunft (Minuten). */
export function delayTone(minutes: number | null | undefined, late?: boolean): Tone {
  if (late) return "bad";
  const m = minutes ?? 0;
  if (m >= 30) return "bad";
  if (m >= 10) return "warn";
  return "good";
}

/** Abstand zweier Zeitpunkte in ganzen Minuten (positiv, wenn b nach a liegt). */
export function minutesBetween(a: string, b: string): number {
  return Math.round((new Date(b).getTime() - new Date(a).getTime()) / 60000);
}

/** „vor 3 min“ relativ zur (Simulations-)Uhrzeit. */
export function ago(iso: string | null, nowIso: string): string {
  if (!iso) return "–";
  const m = minutesBetween(iso, nowIso);
  if (m < 1) return "gerade eben";
  if (m < 60) return `vor ${m} min`;
  return `vor ${Math.floor(m / 60)} h ${m % 60} min`;
}
