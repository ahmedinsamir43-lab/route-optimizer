"use client";

import type { CostSettings, EmissionType } from "@/lib/types";

const FIELDS: {
  key: "consumption" | "fuelPrice" | "hourlyWage";
  label: string;
  unit: string;
  step: number;
  max: number;
}[] = [
  { key: "consumption", label: "Verbrauch", unit: "L/100 km", step: 0.1, max: 100 },
  { key: "fuelPrice", label: "Spritpreis", unit: "€/L", step: 0.01, max: 20 },
  { key: "hourlyWage", label: "Fahrer-Stundenlohn", unit: "€/Std.", step: 0.5, max: 1000 },
];

const EMISSION: { value: EmissionType; label: string }[] = [
  { value: "GASOLINE", label: "Benzin" },
  { value: "DIESEL", label: "Diesel" },
  { value: "HYBRID", label: "Hybrid" },
];

export function CostSettingsPanel({
  value,
  onChange,
}: {
  value: CostSettings;
  onChange: (next: CostSettings) => void;
}) {
  return (
    <fieldset className="grid grid-cols-2 gap-3">
      <legend className="mb-1.5 text-sm font-semibold text-slate-700">Kostenparameter</legend>
      {FIELDS.map((f) => (
        <label key={f.key} className="flex flex-col gap-1 text-xs text-slate-600">
          {f.label}
          <span className="flex items-center rounded-md border border-slate-300 bg-white focus-within:border-blue-500 focus-within:ring-2 focus-within:ring-blue-200">
            <input
              type="number"
              min={0}
              max={f.max}
              step={f.step}
              value={Number.isFinite(value[f.key]) ? value[f.key] : ""}
              onChange={(e) => onChange({ ...value, [f.key]: e.target.valueAsNumber })}
              className="w-full min-w-0 rounded-md px-2 py-1.5 text-right text-sm text-slate-900 focus:outline-none"
            />
            <span className="pr-2 whitespace-nowrap text-slate-400">{f.unit}</span>
          </span>
        </label>
      ))}
      <label className="flex flex-col gap-1 text-xs text-slate-600">
        Kraftstoffart
        <select
          value={value.emissionType}
          onChange={(e) => onChange({ ...value, emissionType: e.target.value as EmissionType })}
          className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900 focus:border-blue-500 focus:ring-2 focus:ring-blue-200 focus:outline-none"
        >
          {EMISSION.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
    </fieldset>
  );
}
