import type { Kpi } from "./types";
import { fmt } from "./format";

/** Dokumentation je Kennzahl: Formel und Datenbasis (siehe docs/ARCHITECTURE.md). */
export const KPI_META: Record<string, { formula: string; basis: string; action?: string }> = {
  active_vehicles: {
    formula: "Anzahl Fahrzeuge mit Tour im Status „unterwegs“ oder „abgebrochen“",
    basis: "Touren des Betriebstags, Ist-Zustand zur Simulationszeit",
  },
  available_drivers: {
    formula: "Fahrer ohne offene Tour und ohne Abwesenheit",
    basis: "Fahrerstammdaten, Abwesenheiten, Touren des Betriebstags",
  },
  open_orders: {
    formula: "Aufträge im Status „Neu“ oder „Offen“ (noch keiner Tour zugeordnet)",
    basis: "Auftragsbestand (ohne Archiv)",
    action: "orders",
  },
  active_tours: {
    formula: "Touren im Status „unterwegs“ oder „abgebrochen“",
    basis: "Touren des Betriebstags",
    action: "tours",
  },
  due_today: {
    formula: "Aufträge mit Lieferfensterende heute, weder zugestellt noch storniert",
    basis: "Auftragsbestand, operativer Status aus dem Tourverlauf",
  },
  overdue_orders: {
    formula: "Aufträge mit Status „verspätet“ oder überschrittenem Lieferfenster ohne Zustellung",
    basis: "Auftragsbestand, ETA-Fortschreibung der Touren",
  },
  on_time_delivery: {
    formula:
      "pünktliche Zustellungen ÷ Zustellungen × 100; pünktlich = Ankunft ≤ Ende des Lieferfensters",
    basis: "Abgeschlossene Zustellungen des Tages; Vergleich: letzter Betriebstag",
  },
  transport_cost: {
    formula:
      "Σ (Kraftstoff + Personal + Maut + Fahrzeugkosten); Ist-Schätzung für gestartete, Plan für offene Touren",
    basis: "Kostensätze der Konfiguration, Tourverlauf; Soll = Plankosten",
  },
  cost_per_km: {
    formula: "Transportkosten ÷ gefahrene bzw. geplante km",
    basis: "Touren des Betriebstags",
  },
  utilization: {
    formula: "Ø je Tour: max(Gewicht ÷ Nutzlast, Paletten ÷ Stellplätze) × 100",
    basis: "Ladung der Touren und Fahrzeugkapazitäten",
  },
  saved_km: {
    formula:
      "Σ (km Referenzplanung − km optimierte Planung); Referenz = Auftragseingangsreihenfolge",
    basis: "Prognostizierte Einsparung aus dem Routenoptimierer (Plan, nicht gemessen)",
  },
  saved_cost: {
    formula: "Σ (Kosten Referenzplanung − Kosten optimierte Planung)",
    basis: "Prognostizierte Einsparung aus dem Routenoptimierer (Plan, nicht gemessen)",
  },
  critical_tours: {
    formula: "Touren mit Verspätung ≥ 30 min, drohender Zeitfensterverletzung oder Fahrzeugausfall",
    basis: "Regelwerk des Control Towers, Ist-Zustand zur Simulationszeit",
    action: "critical",
  },
};

export function formatKpiValue(kpi: Pick<Kpi, "unit" | "value">): string {
  if (kpi.value === null) return "–";
  switch (kpi.unit) {
    case "percent":
      return fmt.pct(kpi.value);
    case "eur":
      return fmt.eur(kpi.value);
    case "eur_per_km":
      return `${fmt.two(kpi.value)} €`;
    case "km":
      return fmt.km(kpi.value);
    default:
      return fmt.int(kpi.value);
  }
}

export function formatDelta(kpi: Kpi): string | null {
  if (!kpi.delta) return null;
  const { absolute, relative } = kpi.delta;
  const sign = absolute > 0 ? "+" : absolute < 0 ? "−" : "±";
  if (kpi.unit === "percent") return `${sign}${fmt.one(Math.abs(absolute))} Pp.`;
  if (relative === null) return `${sign}${fmt.one(Math.abs(absolute))}`;
  return `${sign}${fmt.one(Math.abs(relative))} %`;
}

export function deltaTone(kpi: Kpi): "good" | "bad" | "idle" {
  if (!kpi.delta || kpi.higher_is_better === null || Math.abs(kpi.delta.absolute) < 1e-9) {
    return "idle";
  }
  const up = kpi.delta.absolute > 0;
  return up === kpi.higher_is_better ? "good" : "bad";
}

export function kpiSubline(kpi: Kpi): string | null {
  const c = kpi.context as Record<string, number | string | boolean | undefined>;
  switch (kpi.id) {
    case "active_vehicles":
      return `von ${c.fleet} · ${c.planned} geplant`;
    case "available_drivers":
      return `von ${c.total} · ${c.absent} abwesend`;
    case "open_orders":
      return c.urgent ? `${c.urgent} dringend` : "keine dringenden";
    case "active_tours":
      return `${c.completed} abgeschl. · ${c.planned} geplant`;
    case "on_time_delivery":
      return kpi.target !== null
        ? `Ziel ${fmt.int(kpi.target)} % · ${c.on_time}/${c.deliveries}`
        : null;
    case "transport_cost":
      return kpi.plan !== null ? `Plan ${fmt.eur(kpi.plan)} · Prognose` : null;
    case "utilization":
      return kpi.target !== null ? `Ziel ${fmt.int(kpi.target)} %` : null;
    case "saved_km":
    case "saved_cost":
      return "Prognose ggü. Referenz";
    default:
      return null;
  }
}
