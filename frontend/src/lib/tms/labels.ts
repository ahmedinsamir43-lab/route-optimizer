import type { Tone } from "./status";

/** Fachliche Beschriftungen der Phasen 2–6 (Werte aus der Schnittstelle → Deutsch). */

export const ORDER_STATUS_TONE: Record<string, Tone> = {
  new: "violet",
  open: "accent",
  planned: "idle",
  assigned: "idle",
  pickup: "accent",
  in_transit: "accent",
  delivered: "good",
  delayed: "warn",
  cancelled: "bad",
};

export const PRIORITY: Record<string, { label: string; tone: Tone }> = {
  normal: { label: "Normal", tone: "idle" },
  high: { label: "Hoch", tone: "warn" },
  urgent: { label: "Dringend", tone: "bad" },
};

export const AVAILABILITY: Record<string, { label: string; tone: Tone }> = {
  available: { label: "Verfügbar", tone: "good" },
  in_use: { label: "Im Einsatz", tone: "accent" },
  maintenance: { label: "Wartung", tone: "warn" },
  breakdown: { label: "Ausfall", tone: "bad" },
};

export const INCIDENT_STATUS: Record<string, { label: string; tone: Tone }> = {
  open: { label: "Offen", tone: "bad" },
  acknowledged: { label: "Zur Kenntnis", tone: "warn" },
  in_progress: { label: "In Bearbeitung", tone: "accent" },
  resolved: { label: "Erledigt", tone: "good" },
};

export const PROPOSAL_STATUS: Record<string, { label: string; tone: Tone }> = {
  pending: { label: "Offen", tone: "warn" },
  accepted: { label: "Übernommen", tone: "good" },
  rejected: { label: "Verworfen", tone: "idle" },
  stale: { label: "Veraltet", tone: "idle" },
};

export const PROPOSAL_KIND: Record<string, string> = {
  reoptimize: "Neuoptimierung",
  replacement: "Ersatzfahrzeug",
  auto_plan: "Tagesplanung (VRP)",
};

export const ROLE_LABEL: Record<string, string> = {
  admin: "Administrator",
  dispatcher: "Disponent",
  controlling: "Controlling",
  driver: "Fahrer",
  viewer: "Lesezugriff",
};

export const TOUR_STATUS_TONE: Record<string, Tone> = {
  draft: "violet",
  released: "accent",
  assigned: "accent",
  in_progress: "accent",
  completed: "good",
  aborted: "bad",
  cancelled: "idle",
};

export const STOP_STATUS: Record<string, { label: string; tone: Tone }> = {
  open: { label: "Offen", tone: "idle" },
  arrived: { label: "Angekommen", tone: "accent" },
  done: { label: "Zugestellt", tone: "good" },
  failed: { label: "Nicht zugestellt", tone: "bad" },
  transferred: { label: "Umgeladen", tone: "violet" },
};

export const ACTIVITY: Record<string, string> = {
  driving: "Fahrt",
  break: "Pause",
  unloading: "Entladung",
  waiting: "Wartezeit",
};

/** Tätigkeiten im Sinne des Fahrtenschreibers (Lenk- und Ruhezeiten) */
export const DUTY_ACTIVITY: Record<string, string> = {
  driving: "Lenken",
  work: "Andere Arbeit",
  available: "Bereitschaft",
  break: "Pause",
  rest: "Ruhezeit",
  unknown: "Unbekannt",
};

export const AUDIT_ACTION: Record<string, string> = {
  create: "angelegt",
  update: "geändert",
  delete: "gelöscht",
  release: "freigegeben",
  unrelease: "Freigabe zurückgenommen",
  cancel: "storniert",
  resume: "fortgesetzt",
  change_orders: "Aufträge geändert",
  propose_reoptimize: "Neuoptimierung vorgeschlagen",
  propose_replacement: "Ersatzfahrzeug vorgeschlagen",
  propose_auto_plan: "Tagesplanung berechnet",
  accept: "Vorschlag übernommen",
  reject: "Vorschlag verworfen",
  import: "Import",
  notify_customer: "Kunde benachrichtigt",
  scenario: "Szenario simuliert",
  maintenance: "Wartung erfasst",
  absence_add: "Abwesenheit erfasst",
  absence_remove: "Abwesenheit entfernt",
  driver_start: "Tour gestartet (Fahrer)",
  driver_arrive: "Ankunft gemeldet",
  driver_complete: "Zustellung bestätigt",
  driver_fail: "Zustellung gescheitert",
  driver_activity: "Tätigkeit gemeldet",
  driver_report: "Meldung des Fahrers",
  password_change: "Passwort geändert",
  pair_device: "Fahrergerät-Kopplung erzeugt",
  device_login: "Anmeldung per Kopplungscode",
  driver_duty: "Tätigkeit gemeldet",
};

export const ENTITY: Record<string, string> = {
  order: "Auftrag",
  tour: "Tour",
  customer: "Kunde",
  depot: "Depot",
  vehicle: "Fahrzeug",
  driver: "Fahrer",
  proposal: "Vorschlag",
  incident: "Ereignis",
  dispatch: "Disposition",
  settings: "Einstellungen",
  user: "Benutzer",
};

export function auditAction(action: string): string {
  if (action.startsWith("status_")) return `Status → ${action.slice(7)}`;
  if (action.startsWith("incident_")) return `Ereignis: ${action.slice(9)}`;
  return AUDIT_ACTION[action] ?? action;
}

export const LICENSES = ["B", "C1", "C1E", "C", "CE"] as const;

export const REQUIREMENTS = [
  "Hebebühne",
  "Hubwagen",
  "Kühlung",
  "Avis erforderlich",
  "Gefahrgut (ADR)",
  "Seitenentladung",
];

/** ISO-Datum (Europe/Berlin) eines Zeitpunkts. */
export function berlinDate(iso: string | Date): string {
  const d = typeof iso === "string" ? new Date(iso) : iso;
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Berlin" }).format(d);
}

/** Uhrzeit HH:MM (Europe/Berlin). */
export function berlinTime(iso: string): string {
  return new Intl.DateTimeFormat("de-DE", {
    timeZone: "Europe/Berlin",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

/** Datum + Uhrzeit (lokal Europe/Berlin) → ISO mit Offset. */
export function berlinIso(day: string, hhmm: string): string {
  // Offset aus der Zeitzone für diesen Tag ermitteln (MEZ/MESZ)
  const probe = new Date(`${day}T12:00:00Z`);
  const local = new Date(probe.toLocaleString("en-US", { timeZone: "Europe/Berlin" }));
  const utc = new Date(probe.toLocaleString("en-US", { timeZone: "UTC" }));
  const offsetMin = Math.round((local.getTime() - utc.getTime()) / 60000);
  const sign = offsetMin >= 0 ? "+" : "-";
  const abs = Math.abs(offsetMin);
  const off = `${sign}${String(Math.floor(abs / 60)).padStart(2, "0")}:${String(abs % 60).padStart(2, "0")}`;
  return `${day}T${hhmm}:00${off}`;
}

export function addDays(day: string, n: number): string {
  const d = new Date(`${day}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

export const dayLabel = (day: string) =>
  new Intl.DateTimeFormat("de-DE", {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${day}T12:00:00Z`));

/** Adresse und Ort zusammenführen, ohne den Ort zu wiederholen, wenn er bereits in der Adresse steht. */
export function joinAddress(address?: string | null, city?: string | null): string {
  if (!address) return city ?? "";
  if (!city || address.toLowerCase().includes(city.toLowerCase())) return address;
  return `${address}, ${city}`;
}
