import {
  BarChart3,
  Banknote,
  CalendarRange,
  ClipboardList,
  Gauge,
  LayoutDashboard,
  Map as MapIcon,
  RadioTower,
  Route,
  Settings,
  Truck,
  Users,
  type LucideIcon,
} from "lucide-react";

import type { MessageKey } from "@/i18n";

export interface PlatformModule {
  slug: string;
  href: string;
  label: MessageKey;
  icon: LucideIcon;
  /** Umsetzungsphase laut IMPLEMENTATION_PLAN.md; "live" = bereits nutzbar */
  phase: number;
  available: boolean;
  summary: string;
  planned: string[];
}

/** Zentrale Modulliste: Grundlage für Navigation, Platzhalterseiten und Schnellzugriffe. */
export const MODULES: PlatformModule[] = [
  {
    slug: "",
    href: "/",
    label: "nav.dashboard",
    icon: LayoutDashboard,
    phase: 1,
    available: true,
    summary: "Operative Gesamtübersicht",
    planned: [],
  },
  {
    slug: "tourenplanung",
    href: "/tourenplanung",
    label: "nav.planning",
    icon: Route,
    phase: 1,
    available: true,
    summary: "Bestehender Routenoptimierer mit allen Funktionen",
    planned: [
      "Aufträge aus dem Auftragsmanagement übernehmen",
      "Mehrfahrzeug-Planung mit Kapazitäten",
      "Varianten vergleichen, Touren speichern und freigeben",
    ],
  },
  {
    slug: "live-karte",
    href: "/live-karte",
    label: "nav.liveMap",
    icon: MapIcon,
    phase: 1,
    available: true,
    summary: "Vollbildkarte aller Fahrzeuge und Touren",
    planned: ["GPS-Simulator mit Steuerung", "Echtzeitübertragung (WebSocket)"],
  },
  {
    slug: "auftraege",
    href: "/auftraege",
    label: "nav.orders",
    icon: ClipboardList,
    phase: 2,
    available: true,
    summary: "Transportaufträge anlegen, importieren, verwalten und an die Optimierung übergeben",
    planned: [
      "Anlegen, Bearbeiten, Archivieren mit Statushistorie",
      "Excel-/CSV-Import mit Validierung, Export",
      "Suche, Filter, Mehrfachauswahl und Übergabe an den Routenoptimierer",
    ],
  },
  {
    slug: "disposition",
    href: "/disposition",
    label: "nav.dispatch",
    icon: CalendarRange,
    phase: 2,
    available: true,
    summary: "Zeitleiste (Gantt) je Fahrer bzw. Fahrzeug mit Restriktionsprüfung",
    planned: [
      "Fahr-, Lade-, Warte- und Pausenzeiten, Zeitfenster und Konflikte",
      "Zuordnung per Drag-and-drop mit Begründung unzulässiger Zuweisungen",
      "Tages-, Wochen- und Monatsansicht",
    ],
  },
  {
    slug: "fahrer",
    href: "/fahrer",
    label: "nav.drivers",
    icon: Users,
    phase: 2,
    available: true,
    summary: "Fahrerstammdaten, Verfügbarkeit, Arbeits- und Lenkzeiten",
    planned: [
      "Stammdatenpflege und Führerscheinklassen",
      "Trennung geplanter, geschätzter und Tachographen-Lenkzeiten",
    ],
  },
  {
    slug: "fuhrpark",
    href: "/fuhrpark",
    label: "nav.fleet",
    icon: Truck,
    phase: 2,
    available: true,
    summary: "Fahrzeuge, Kapazitäten, Kosten, Wartung",
    planned: ["Stammdatenpflege", "Wartungsplanung", "Telematik-Schnittstelle"],
  },
  {
    slug: "control-tower",
    href: "/control-tower",
    label: "nav.controlTower",
    icon: RadioTower,
    phase: 4,
    available: true,
    summary: "Frühwarnsystem mit Handlungsempfehlungen und Vorher-Nachher-Vergleich",
    planned: [
      "Ereignisklassifikation (Information, Warnung, Kritisch)",
      "Dynamische Neuoptimierung mit Bestätigung durch den Disponenten",
    ],
  },
  {
    slug: "analytics",
    href: "/analytics",
    label: "nav.analytics",
    icon: BarChart3,
    phase: 5,
    available: true,
    summary: "Performance-, Wirtschaftlichkeits- und Optimierungskennzahlen",
    planned: ["Interaktive Diagramme mit Drill-down", "Export als Excel, CSV, PDF"],
  },
  {
    slug: "kunden-finanzen",
    href: "/kunden-finanzen",
    label: "nav.finance",
    icon: Banknote,
    phase: 5,
    available: true,
    summary: "Kunden, Erlöse, Deckungsbeiträge",
    planned: ["Wirtschaftlichkeit je Kunde und Tour", "Kostenentwicklung"],
  },
  {
    slug: "api-kosten",
    href: "/api-kosten",
    label: "nav.apiCosts",
    icon: Gauge,
    phase: 5,
    available: false,
    summary:
      "Verbrauch, Kontingente und Budget externer APIs – bewusst nicht Teil der aktuellen Ausbaustufe",
    planned: ["Budgetwarnungen bei 50/75/90/100 %", "Preise und Freikontingente konfigurierbar"],
  },
  {
    slug: "einstellungen",
    href: "/einstellungen",
    label: "nav.settings",
    icon: Settings,
    phase: 6,
    available: true,
    summary: "Benutzer, Rollen, Kostensätze, Datenschutz",
    planned: ["Rollen und Rechte", "Aufbewahrungsfristen für GPS-Daten", "Kostensätze"],
  },
];

export const moduleBySlug = (slug: string) => MODULES.find((m) => m.slug === slug);
