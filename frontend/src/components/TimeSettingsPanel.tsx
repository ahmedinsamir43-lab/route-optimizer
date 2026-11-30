"use client";

import type { TimeSettings } from "@/lib/types";

/** Zeitplanung: Abfahrt, Lenk- und Ruhezeiten, Schichtlänge, tageszeitabhängige Fahrzeiten. */
export function TimeSettingsPanel({
  value,
  onChange,
}: {
  value: TimeSettings;
  onChange: (next: TimeSettings) => void;
}) {
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1.5 text-sm font-semibold text-fg-muted">Zeitplanung</legend>
      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1 text-xs text-fg-muted">
          Abfahrt
          <span className="flex items-center gap-1">
            <input
              type="datetime-local"
              value={value.startTime}
              onChange={(e) => onChange({ ...value, startTime: e.target.value })}
              className="w-full min-w-0 rounded-md border border-line-strong bg-surface px-2 py-1.5 text-sm text-fg focus:border-accent focus:ring-2 focus:ring-accent/30 focus:outline-none"
            />
          </span>
          <span className="text-[11px] text-fg-subtle">
            {value.startTime ? (
              <button
                type="button"
                onClick={() => onChange({ ...value, startTime: "" })}
                className="underline hover:text-fg"
              >
                auf „jetzt“ zurücksetzen
              </button>
            ) : (
              "leer = jetzt"
            )}
          </span>
        </label>
        <label className="flex flex-col gap-1 text-xs text-fg-muted">
          Max. Schichtlänge
          <span className="flex items-center rounded-md border border-line-strong bg-surface focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/30">
            <input
              type="number"
              min={1}
              max={24}
              step={0.5}
              value={Number.isFinite(value.maxShiftHours) ? value.maxShiftHours : ""}
              placeholder="keine"
              onChange={(e) => onChange({ ...value, maxShiftHours: e.target.valueAsNumber })}
              className="w-full min-w-0 rounded-md bg-transparent px-2 py-1.5 text-right text-sm text-fg focus:outline-none"
            />
            <span className="pr-2 text-fg-subtle">h</span>
          </span>
          <span className="text-[11px] text-fg-subtle">leer = keine Grenze</span>
        </label>
      </div>
      <label className="flex items-start gap-2 text-xs text-fg-muted">
        <input
          type="checkbox"
          checked={value.breaksEnabled}
          onChange={(e) => onChange({ ...value, breaksEnabled: e.target.checked })}
          className="mt-0.5 h-4 w-4 rounded border-line-strong accent-accent"
        />
        <span>
          Lenk- und Ruhezeiten einplanen
          <span className="block text-[11px] text-fg-subtle">
            45 min Pause nach 4,5 h Lenkzeit, max. 9 h Lenkzeit (VO (EG) 561/2006)
          </span>
        </span>
      </label>
      <label className="flex items-start gap-2 text-xs text-fg-muted">
        <input
          type="checkbox"
          checked={value.timeProfileEnabled}
          onChange={(e) => onChange({ ...value, timeProfileEnabled: e.target.checked })}
          className="mt-0.5 h-4 w-4 rounded border-line-strong accent-accent"
        />
        <span>
          Tageszeitabhängige Fahrzeiten
          <span className="block text-[11px] text-fg-subtle">
            Berufsverkehr und Nacht über ein Verkehrsprofil berücksichtigen
          </span>
        </span>
      </label>
    </fieldset>
  );
}
