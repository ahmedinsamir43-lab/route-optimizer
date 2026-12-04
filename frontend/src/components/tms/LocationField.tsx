"use client";

import { MapPin, Search } from "lucide-react";
import { useState } from "react";

import { Button, Field, FormGrid, Input } from "@/components/ui/Form";
import { api, enc } from "@/lib/tms/api";
import { joinAddress } from "@/lib/tms/labels";

export interface LocationValue {
  name: string;
  address: string;
  city: string;
  lat: number | null;
  lng: number | null;
}

export const emptyLocation = (): LocationValue => ({
  name: "",
  address: "",
  city: "",
  lat: null,
  lng: null,
});

interface GeoResult {
  label: string;
  address: string;
  city: string;
  lat: number;
  lng: number;
  precision: "address" | "place" | "city";
  source: string;
}

/**
 * Standortangabe mit Adresssuche (OpenStreetMap Nominatim bzw. Ortsverzeichnis, kostenfrei).
 * Koordinaten können auch manuell eingetragen werden; ohne Koordinaten wird beim Speichern
 * das Stadtzentrum laut Ortsverzeichnis verwendet.
 */
export function LocationField({
  value,
  onChange,
  nameLabel = "Bezeichnung",
}: {
  value: LocationValue;
  onChange: (v: LocationValue) => void;
  nameLabel?: string;
}) {
  const [results, setResults] = useState<GeoResult[] | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const set = (patch: Partial<LocationValue>) => onChange({ ...value, ...patch });

  const search = async () => {
    const q = joinAddress(value.address, value.city) || value.name;
    if (q.trim().length < 2) {
      setNote("Bitte Adresse oder Ort eingeben");
      return;
    }
    setLoading(true);
    try {
      const r = await api<{
        results: GeoResult[];
        attribution: string | null;
        error: string | null;
      }>("GET", `geocode?q=${enc(q)}`);
      setResults(r.results);
      setNote(
        [r.error, r.attribution, r.results.length ? null : "Keine Treffer"]
          .filter(Boolean)
          .join(" · ") || null,
      );
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <Field label={nameLabel} required>
        {(id) => (
          <Input
            id={id}
            value={value.name}
            maxLength={120}
            onChange={(e) => set({ name: e.target.value })}
          />
        )}
      </Field>
      <FormGrid>
        <Field label="Straße, Hausnummer, PLZ">
          {(id) => (
            <Input
              id={id}
              value={value.address}
              maxLength={200}
              onChange={(e) => set({ address: e.target.value, lat: null, lng: null })}
            />
          )}
        </Field>
        <Field label="Ort" required>
          {(id) => (
            <Input
              id={id}
              value={value.city}
              maxLength={80}
              onChange={(e) => set({ city: e.target.value, lat: null, lng: null })}
            />
          )}
        </Field>
      </FormGrid>
      <div className="flex flex-wrap items-end gap-2">
        <Button size="sm" icon={Search} busy={loading} onClick={search}>
          Adresse suchen
        </Button>
        <label className="flex w-28 flex-col gap-0.5 text-[11px] text-fg-subtle">
          Breite
          <Input
            type="number"
            step="0.00001"
            value={value.lat ?? ""}
            onChange={(e) => set({ lat: e.target.value === "" ? null : Number(e.target.value) })}
          />
        </label>
        <label className="flex w-28 flex-col gap-0.5 text-[11px] text-fg-subtle">
          Länge
          <Input
            type="number"
            step="0.00001"
            value={value.lng ?? ""}
            onChange={(e) => set({ lng: e.target.value === "" ? null : Number(e.target.value) })}
          />
        </label>
        <span className="pb-1.5 text-[11px] text-fg-subtle">
          {value.lat != null && value.lng != null ? (
            <span className="inline-flex items-center gap-1 text-good-text">
              <MapPin className="h-3 w-3" aria-hidden /> Koordinaten gesetzt
            </span>
          ) : (
            "ohne Koordinaten: Stadtzentrum laut Ortsverzeichnis"
          )}
        </span>
      </div>
      {results && results.length > 0 && (
        <ul className="flex max-h-44 flex-col overflow-y-auto rounded-lg border border-line text-xs">
          {results.map((r) => (
            <li key={`${r.lat},${r.lng},${r.label}`}>
              <button
                type="button"
                onClick={() => {
                  onChange({
                    name: value.name || r.city,
                    address: r.address || value.address,
                    city: r.city || value.city,
                    lat: Number(r.lat.toFixed(5)),
                    lng: Number(r.lng.toFixed(5)),
                  });
                  setResults(null);
                }}
                className="flex w-full flex-col px-3 py-1.5 text-left hover:bg-surface-2"
              >
                <span className="text-fg">{r.label}</span>
                <span className="text-fg-subtle">
                  {r.source} · Genauigkeit:{" "}
                  {r.precision === "address"
                    ? "Adresse"
                    : r.precision === "place"
                      ? "Ort"
                      : "Stadtzentrum"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {note && <p className="text-[11px] text-fg-subtle">{note}</p>}
    </div>
  );
}
