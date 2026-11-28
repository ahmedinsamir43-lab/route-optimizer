"use client";

import { APIProvider } from "@vis.gl/react-google-maps";
import { useRef, useState } from "react";

import { optimizeRoute } from "@/lib/api";
import { formatDuration, formatKm, formatLiters } from "@/lib/format";
import type {
  CostSettings,
  OptimizationMode,
  OptimizeRequest,
  OptimizeResponse,
  StopInput,
} from "@/lib/types";
import { CostSettingsPanel } from "./CostSettingsPanel";
import { ModeToggle } from "./ModeToggle";
import { ResultCards } from "./ResultCards";
import { RouteMap } from "./RouteMap";
import { StopList, roleOf } from "./StopList";

const API_KEY = process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY ?? "";
const MAX_STOPS = 25;
const DEFAULT_SERVICE = 15;

const INITIAL_STOPS: StopInput[] = [
  { id: "s1", address: "", serviceMinutes: 0 },
  { id: "s2", address: "", serviceMinutes: DEFAULT_SERVICE },
  { id: "s3", address: "", serviceMinutes: DEFAULT_SERVICE },
  { id: "s4", address: "", serviceMinutes: 0 },
];

export function buildRequest(
  stops: StopInput[],
  roundTrip: boolean,
  settings: CostSettings,
  mode: OptimizationMode,
): OptimizeRequest {
  const list = stops.map((s) => ({
    address: s.address.trim(),
    service_time_minutes: s.serviceMinutes,
    place_id: s.placeId ?? null,
  }));
  if (roundTrip && list[0]) {
    list.push({ ...list[0], service_time_minutes: 0 });
  }
  return {
    stops: list,
    fuel_consumption_l_per_100km: settings.consumption,
    fuel_price_eur_per_l: settings.fuelPrice,
    hourly_wage_eur: settings.hourlyWage,
    mode,
    emission_type: settings.emissionType,
  };
}

function Panel({ title, children }: { title?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      {title && <h2 className="mb-3 text-sm font-semibold text-slate-800">{title}</h2>}
      {children}
    </section>
  );
}

function DashboardContent() {
  const [stops, setStops] = useState<StopInput[]>(INITIAL_STOPS);
  const [roundTrip, setRoundTrip] = useState(false);
  const [bulkService, setBulkService] = useState(DEFAULT_SERVICE);
  const [settings, setSettings] = useState<CostSettings>({
    consumption: 7.5,
    fuelPrice: 1.75,
    hourlyWage: 25,
    emissionType: "GASOLINE",
  });
  const [mode, setMode] = useState<OptimizationMode>("TOTAL_COST");
  const [result, setResult] = useState<OptimizeResponse | null>(null);
  const [resultRoundTrip, setResultRoundTrip] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const nextId = useRef(INITIAL_STOPS.length + 1);

  const addStop = () => {
    if (stops.length >= MAX_STOPS) return;
    const stop: StopInput = {
      id: `s${nextId.current++}`,
      address: "",
      serviceMinutes: DEFAULT_SERVICE,
    };
    // Neuer Zwischenstopp vor dem Ziel (bei Rundtour am Ende)
    setStops((prev) =>
      roundTrip ? [...prev, stop] : [...prev.slice(0, -1), stop, ...prev.slice(-1)],
    );
  };

  const applyBulkService = () =>
    setStops((prev) =>
      prev.map((s, i) =>
        roleOf(i, prev.length, roundTrip) === "stop" ? { ...s, serviceMinutes: bulkService } : s,
      ),
    );

  const settingsValid = [settings.consumption, settings.fuelPrice, settings.hourlyWage].every(
    (v) => Number.isFinite(v) && v >= 0,
  );
  const filled = stops.filter((s) => s.address.trim()).length;
  const canSubmit = !loading && settingsValid && filled === stops.length && stops.length >= 2;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    setLoading(true);
    setError(null);
    try {
      const response = await optimizeRoute(buildRequest(stops, roundTrip, settings, mode));
      setResult(response);
      setResultRoundTrip(roundTrip);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const primary = result?.primary_route;
  const alt = result?.alternative_route;

  return (
    <div className="mx-auto grid w-full max-w-[1600px] gap-4 p-4 lg:grid-cols-[minmax(380px,460px)_1fr]">
      {/* Eingabebereich */}
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Panel title="Stopps">
          <StopList
            stops={stops}
            roundTrip={roundTrip}
            onChange={setStops}
            onRemove={(id) => setStops((prev) => prev.filter((s) => s.id !== id))}
          />
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={addStop}
              disabled={stops.length >= MAX_STOPS}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              + Zwischenstopp
            </button>
            <label className="ml-auto flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={roundTrip}
                onChange={(e) => setRoundTrip(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-blue-600"
              />
              Rundtour (zurück zum Start)
            </label>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
            <label className="flex items-center gap-1 text-sm text-slate-600">
              <input
                type="number"
                min={0}
                max={1440}
                value={bulkService}
                aria-label="Aufenthaltsdauer für alle Zwischenstopps in Minuten"
                onChange={(e) => setBulkService(Math.max(0, e.target.valueAsNumber || 0))}
                className="w-16 rounded-md border border-slate-300 px-1.5 py-1.5 text-right text-sm text-slate-900"
              />
              min
            </label>
            <button
              type="button"
              onClick={applyBulkService}
              className="rounded-md bg-slate-100 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-200"
            >
              Aufenthaltsdauer für alle Zwischenstopps übernehmen
            </button>
          </div>
          <p className="mt-2 text-xs text-slate-500">
            Reihenfolge per Ziehen am Griff ändern. Erster Eintrag = Start
            {roundTrip ? ", Ziel = Start" : ", letzter Eintrag = Ziel"}; optimiert werden die
            Zwischenstopps. Höchstens {MAX_STOPS} Stopps.
          </p>
        </Panel>

        <Panel>
          <CostSettingsPanel value={settings} onChange={setSettings} />
        </Panel>

        <Panel>
          <ModeToggle value={mode} onChange={setMode} />
          <button
            type="submit"
            disabled={!canSubmit}
            className="mt-4 w-full rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {loading ? "Optimiere …" : "Route optimieren"}
          </button>
          {filled < stops.length && (
            <p className="mt-2 text-xs text-slate-500">Bitte alle Adressfelder ausfüllen.</p>
          )}
          {error && (
            <p role="alert" className="mt-3 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-700">
              {error}
            </p>
          )}
        </Panel>
      </form>

      {/* Ergebnis und Karte */}
      <div className="flex min-w-0 flex-col gap-4">
        {result ? (
          <ResultCards result={result} />
        ) : (
          <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-sm text-slate-500">
            Adressen eingeben und „Route optimieren“ wählen. Hier erscheinen danach Fahrzeit,
            Einsatzzeit, Kilometer, Kosten und die Ersparnis gegenüber der eingegebenen Reihenfolge.
          </div>
        )}

        {result && result.warnings.length > 0 && (
          <ul className="rounded-lg bg-amber-50 px-4 py-2 text-xs text-amber-800">
            {result.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}

        <div className="grid min-h-0 flex-1 gap-4 xl:grid-cols-[1fr_300px]">
          <div className="min-h-[440px]">
            {API_KEY ? (
              <RouteMap result={result} roundTrip={resultRoundTrip} />
            ) : (
              <div className="flex h-full min-h-[440px] items-center justify-center rounded-xl border border-slate-200 bg-slate-100 p-6 text-center text-sm text-slate-600">
                Karte nicht verfügbar: NEXT_PUBLIC_GOOGLE_MAPS_API_KEY bzw. GOOGLE_MAPS_API_KEY ist
                nicht gesetzt (siehe .env.example).
              </div>
            )}
          </div>

          {result && (
            <aside className="flex flex-col gap-3">
              <Panel title="Optimierte Reihenfolge">
                <ol className="flex flex-col gap-1.5 text-sm">
                  {result.stops.map((s, i) => (
                    <li key={`${s.position}-${s.input_index}`} className="flex gap-2">
                      <span className="w-5 shrink-0 text-right font-semibold text-blue-700 tabular-nums">
                        {s.position}.
                      </span>
                      <span className="min-w-0 text-slate-800">
                        {s.address}
                        {s.service_time_minutes > 0 && (
                          <span className="text-slate-500"> · {s.service_time_minutes} min</span>
                        )}
                        {i > 0 && result.optimized.legs[i - 1] && (
                          <span className="block text-xs text-slate-500">
                            +{formatKm(result.optimized.legs[i - 1]!.distance_km)},{" "}
                            {formatDuration(result.optimized.legs[i - 1]!.driving_minutes)} Fahrt
                          </span>
                        )}
                      </span>
                    </li>
                  ))}
                </ol>
              </Panel>

              {primary && (
                <Panel title="Routenvarianten (Google)">
                  <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-slate-700">
                    <dt className="font-medium text-blue-700">Hauptroute</dt>
                    <dd className="tabular-nums">
                      {formatKm(primary.distance_km)} · {formatDuration(primary.driving_minutes)}
                      {primary.fuel_liters_estimate != null && (
                        <span className="block text-slate-500">
                          ≈ {formatLiters(primary.fuel_liters_estimate)} Kraftstoff
                        </span>
                      )}
                    </dd>
                    {alt && alt.differs_from_primary && (
                      <>
                        <dt className="font-medium text-green-700">{alt.label}</dt>
                        <dd className="tabular-nums">
                          {formatKm(alt.distance_km)} · {formatDuration(alt.driving_minutes)}
                          {alt.fuel_liters_estimate != null && (
                            <span className="block text-slate-500">
                              ≈ {formatLiters(alt.fuel_liters_estimate)} Kraftstoff
                            </span>
                          )}
                        </dd>
                      </>
                    )}
                  </dl>
                  {alt && !alt.differs_from_primary && (
                    <p className="mt-2 text-xs text-slate-500">
                      Google liefert keine von der Hauptroute abweichende Alternative.
                    </p>
                  )}
                  <p className="mt-2 text-[11px] text-slate-400">
                    Verbrauchsschätzung (≈) durch Google, unabhängig vom eingegebenen Verbrauch.
                  </p>
                </Panel>
              )}

              {result.google_maps_urls.length > 0 && (
                <div className="flex flex-col gap-2">
                  {result.google_maps_urls.map((url, i) => (
                    <a
                      key={url}
                      href={url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rounded-lg bg-slate-900 px-4 py-2.5 text-center text-sm font-semibold text-white hover:bg-slate-700"
                    >
                      In Google Maps öffnen
                      {result.google_maps_urls.length > 1 &&
                        ` (Teil ${i + 1}/${result.google_maps_urls.length})`}
                    </a>
                  ))}
                </div>
              )}
            </aside>
          )}
        </div>
      </div>
    </div>
  );
}

export function Dashboard() {
  if (!API_KEY) return <DashboardContent />;
  return (
    <APIProvider apiKey={API_KEY} language="de" region="DE">
      <DashboardContent />
    </APIProvider>
  );
}
