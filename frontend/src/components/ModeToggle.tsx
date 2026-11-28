"use client";

import type { OptimizationMode } from "@/lib/types";

const OPTIONS: { value: OptimizationMode; label: string; hint: string }[] = [
  { value: "TIME", label: "Schnellste Zeit", hint: "minimiert die Fahrzeit (Live-Verkehr)" },
  { value: "DISTANCE", label: "Kürzeste Strecke", hint: "minimiert die Fahrstrecke" },
  {
    value: "TOTAL_COST",
    label: "Niedrigste Gesamtkosten",
    hint: "minimiert Sprit- plus Personalkosten",
  },
];

export function ModeToggle({
  value,
  onChange,
}: {
  value: OptimizationMode;
  onChange: (mode: OptimizationMode) => void;
}) {
  const current = OPTIONS.find((o) => o.value === value);
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-semibold text-fg-muted">Optimierungsziel</legend>
      <div role="radiogroup" className="grid grid-cols-3 gap-1 rounded-lg bg-surface-2 p-1">
        {OPTIONS.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            onClick={() => onChange(o.value)}
            className={`rounded-md px-2 py-1.5 text-xs leading-tight font-medium transition sm:text-sm ${
              value === o.value
                ? "bg-surface text-accent-text shadow-sm ring-1 ring-line dark:bg-surface-3"
                : "text-fg-muted hover:text-fg"
            }`}
          >
            {o.label}
          </button>
        ))}
      </div>
      {current && <p className="mt-1 text-xs text-fg-subtle">Zielfunktion: {current.hint}</p>}
    </fieldset>
  );
}
