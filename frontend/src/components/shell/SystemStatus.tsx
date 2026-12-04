"use client";

import { Activity } from "lucide-react";
import { useState, useSyncExternalStore } from "react";

import { Popover } from "@/components/ui/Overlay";
import { t } from "@/i18n";
import { useTms } from "@/lib/tms/data";
import { fmt } from "@/lib/tms/format";

function subscribe(cb: () => void) {
  const id = window.setInterval(cb, 5000);
  return () => window.clearInterval(id);
}

export function SystemStatus() {
  const { overview, error, updatedAt, health, healthError } = useTms();
  const [open, setOpen] = useState(false);
  const now = useSyncExternalStore(
    subscribe,
    () => Math.floor(Date.now() / 5000) * 5000,
    () => 0,
  );
  const stale = updatedAt !== null && now > 0 && now - updatedAt > 60_000;
  const level: "ok" | "warn" | "down" =
    error && !overview ? "down" : error || stale || healthError ? "warn" : overview ? "ok" : "warn";
  const color = level === "ok" ? "bg-good" : level === "warn" ? "bg-warn" : "bg-bad";
  const label =
    level === "ok" ? "Alle Systeme betriebsbereit" : level === "warn" ? "Eingeschränkt" : "Gestört";

  const rows: [string, string, "ok" | "warn" | "down"][] = [
    [
      "Backend (TMS)",
      error ? error : overview ? "erreichbar" : "wird geladen …",
      error ? "down" : overview ? "ok" : "warn",
    ],
    [
      "Datenquelle",
      overview ? (overview.meta.simulated ? "Demodaten (simuliert)" : "Produktivdaten") : "–",
      overview ? "ok" : "warn",
    ],
    ["Routing im TMS", "Schätzung ohne Anbieterabfragen", "ok"],
    [
      "Routenoptimierer (Google)",
      health
        ? `${health.api_key_configured ? "Schlüssel hinterlegt" : "kein Schlüssel"} · ${
            health.cost_mode === "free" ? "Kostenlos-Modus" : "Erweiterter Modus"
          }`
        : (healthError ?? "wird geprüft …"),
      health ? (health.api_key_configured ? "ok" : "warn") : healthError ? "down" : "warn",
    ],
    [
      "Letzte Aktualisierung",
      updatedAt ? `${fmt.clock(new Date(updatedAt).toISOString())} Uhr (alle 15 s)` : "–",
      stale ? "warn" : "ok",
    ],
  ];

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={`${t("top.systemStatus")}: ${label}`}
        aria-expanded={open}
        className="flex h-9 items-center gap-2 rounded-xl border border-line px-2.5 text-xs text-fg-muted transition hover:bg-surface-2 hover:text-fg"
      >
        <span className="relative flex h-2 w-2">
          {level === "ok" && (
            <span
              className={`absolute inset-0 rounded-full ${color} fleet-marker-pulse`}
              aria-hidden
            />
          )}
          <span className={`relative h-2 w-2 rounded-full ${color}`} aria-hidden />
        </span>
        <Activity className="h-3.5 w-3.5 xl:hidden" aria-hidden />
        <span className="hidden xl:inline">{label}</span>
      </button>
      <Popover open={open} onClose={() => setOpen(false)} className="w-80">
        <p className="border-b border-line px-4 py-3 text-sm font-semibold text-fg">
          {t("top.systemStatus")}
        </p>
        <dl className="divide-y divide-line">
          {rows.map(([name, value, state]) => (
            <div key={name} className="flex items-start gap-3 px-4 py-2.5">
              <span
                className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${
                  state === "ok" ? "bg-good" : state === "warn" ? "bg-warn" : "bg-bad"
                }`}
                aria-hidden
              />
              <dt className="w-36 shrink-0 text-xs text-fg-subtle">{name}</dt>
              <dd className="min-w-0 text-xs text-fg">{value}</dd>
            </div>
          ))}
        </dl>
      </Popover>
    </div>
  );
}
