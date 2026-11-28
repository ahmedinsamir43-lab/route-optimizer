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
      <legend className="mb-1.5 text-sm font-semibold text-slate-700">Optimierungsziel</legend>
      <div role="radiogroup" className="grid grid-cols-3 gap-1 rounded-lg bg-slate-100 p-1">
        {OPTIONS.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            onClick={() => onChange(o.value)}
            className={`rounded-md px-2 py-1.5 text-xs leading-tight font-medium transition sm:text-sm ${
              value === o.value
                ? "bg-white text-blue-700 shadow-sm ring-1 ring-slate-200"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            {o.label}
          </button>
        ))}
      </div>
      {current && <p className="mt-1 text-xs text-slate-500">Zielfunktion: {current.hint}</p>}
    </fieldset>
  );
}
