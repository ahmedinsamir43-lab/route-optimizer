import type { KpiStatus, LiveState, Severity } from "./types";

export type Tone = "good" | "accent" | "warn" | "bad" | "idle" | "violet";

/** Farbwerte für Kartenelemente (Leaflet benötigt konkrete Farben). */
export const TONE_HEX: Record<Tone, string> = {
  good: "#22c55e",
  accent: "#3b82f6",
  warn: "#f97316",
  bad: "#ef4444",
  idle: "#6b7280",
  violet: "#8b5cf6",
};

export const TONE_CLASSES: Record<Tone, { text: string; bg: string; dot: string; ring: string }> = {
  good: { text: "text-good-text", bg: "bg-good-soft", dot: "bg-good", ring: "ring-good/30" },
  accent: {
    text: "text-accent-text",
    bg: "bg-accent-soft",
    dot: "bg-accent",
    ring: "ring-accent/30",
  },
  warn: { text: "text-warn-text", bg: "bg-warn-soft", dot: "bg-warn", ring: "ring-warn/30" },
  bad: { text: "text-bad-text", bg: "bg-bad-soft", dot: "bg-bad", ring: "ring-bad/30" },
  idle: { text: "text-fg-muted", bg: "bg-idle-soft", dot: "bg-idle", ring: "ring-idle/30" },
  violet: {
    text: "text-violet-text",
    bg: "bg-violet-soft",
    dot: "bg-violet",
    ring: "ring-violet/30",
  },
};

export function liveTone(state: LiveState | "idle" | null | undefined): Tone {
  switch (state) {
    case "on_time":
      return "good";
    case "en_route":
      return "accent";
    case "risk":
      return "warn";
    case "critical":
      return "bad";
    default:
      return "idle";
  }
}

export function severityTone(severity: Severity): Tone {
  return severity === "critical" ? "bad" : severity === "warning" ? "warn" : "accent";
}

export function kpiTone(status: KpiStatus): Tone {
  return status === "good"
    ? "good"
    : status === "warning"
      ? "warn"
      : status === "critical"
        ? "bad"
        : "idle";
}

export function windowTone(state: "ok" | "risk" | "late" | null | undefined): Tone {
  return state === "late" ? "bad" : state === "risk" ? "warn" : state === "ok" ? "good" : "idle";
}

export function driverTone(status: string): Tone {
  switch (status) {
    case "available":
      return "good";
    case "driving":
      return "accent";
    case "loading":
      return "violet";
    case "break":
      return "warn";
    default:
      return "idle";
  }
}
