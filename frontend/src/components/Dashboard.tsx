"use client";

import { APIProvider } from "@vis.gl/react-google-maps";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { AccessContext } from "@/lib/access";
import { checkPassword, fetchHealth, optimizeRoute, type Health } from "@/lib/api";
import { formatDuration, formatInt, formatKm, formatLiters } from "@/lib/format";
import { usePrefill, type OptimizerPrefill } from "@/lib/tms/prefill";
import type {
  CostSettings,
  OptimizationMode,
  OptimizeRequest,
  OptimizeResponse,
  StopInput,
  TimeSettings,
} from "@/lib/types";
import { CostSettingsPanel } from "./CostSettingsPanel";
import { OsmRouteMap } from "./OsmRouteMap";
import { ModeToggle } from "./ModeToggle";
import { ResultCards } from "./ResultCards";
import { RouteMap } from "./RouteMap";
import { ScheduleList } from "./ScheduleList";
import { TimeSettingsPanel } from "./TimeSettingsPanel";
import { StopList, roleOf } from "./StopList";

const PASSWORD_STORAGE_KEY = "route-optimizer:password";
const FALLBACK_MAX_STOPS = 12;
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
  time: TimeSettings,
): OptimizeRequest {
  const list = stops.map((s) => ({
    address: s.address.trim(),
    service_time_minutes: s.serviceMinutes,
    place_id: s.placeId ?? null,
    time_window_start: s.windowStart || null,
    time_window_end: s.windowEnd || null,
  }));
  if (roundTrip && list[0]) {
    // Rückkehr zum Start: ohne Aufenthalt und ohne das Zeitfenster des Starts
    list.push({
      ...list[0],
      service_time_minutes: 0,
      time_window_start: null,
      time_window_end: null,
    });
  }
  return {
    stops: list,
    fuel_consumption_l_per_100km: settings.consumption,
    fuel_price_eur_per_l: settings.fuelPrice,
    hourly_wage_eur: settings.hourlyWage,
    mode,
    emission_type: settings.emissionType,
    start_time: time.startTime || null,
    breaks_enabled: time.breaksEnabled,
    max_shift_hours: Number.isFinite(time.maxShiftHours) ? time.maxShiftHours : null,
    time_profile_enabled: time.timeProfileEnabled,
  };
}

function Panel({ title, children }: { title?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-surface p-4 shadow-sm">
      {title && <h2 className="mb-3 text-sm font-semibold text-fg">{title}</h2>}
      {children}
    </section>
  );
}

function readStoredPassword(): string {
  try {
    return sessionStorage.getItem(PASSWORD_STORAGE_KEY) ?? "";
  } catch {
    return "";
  }
}

function storePassword(value: string) {
  try {
    if (value) sessionStorage.setItem(PASSWORD_STORAGE_KEY, value);
    else sessionStorage.removeItem(PASSWORD_STORAGE_KEY);
  } catch {
    /* Speicher nicht verfügbar: Passwort gilt nur für diese Seitenansicht */
  }
}

interface DashboardProps {
  mapsApiKey: string;
  mapId: string;
}

interface ContentProps {
  mapsApiKey: string;
  mapId: string;
  health: Health | null;
  password: string;
  onPasswordChange: (value: string) => void;
  onUsageChanged: () => void;
  /** Aus dem TMS übernommene Tour (Stopps, Standzeiten, Zeitfenster, Startzeit) */
  prefill?: OptimizerPrefill | null;
}

function stopsFromPrefill(prefill: OptimizerPrefill): StopInput[] {
  return prefill.stops.map((s, i) => ({
    id: `p${i + 1}`,
    address: s.address,
    serviceMinutes: s.serviceMinutes,
    windowStart: s.windowStart,
    windowEnd: s.windowEnd,
  }));
}

const USAGE_LABELS: Record<string, string> = {
  matrix_traffic_elements: "Matrix mit Live-Verkehr (Elemente)",
  routes_traffic: "Routen mit Live-Verkehr",
  matrix_elements: "Matrix ohne Verkehr – Reserve (Elemente)",
  routes: "Routen ohne Verkehr – Reserve",
  autocomplete: "Adressvorschläge",
};

function UsagePanel({ health }: { health: Health }) {
  if (!health.usage) return null;
  return (
    <Panel title={health.cost_mode === "free" ? "Kostenlos-Modus" : "Verbrauch"}>
      <p className="mb-3 text-xs text-fg-subtle">
        {health.cost_mode === "free"
          ? health.live_traffic
            ? "Nur kostenfreie Google-Kontingente. Live-Verkehr, solange sein Monatskontingent reicht; danach Reserve ohne Verkehr. Ist auch die Reserve verbraucht, sperrt die App bis zum Monatswechsel."
            : "Nur kostenfreie Google-Kontingente; bei Erreichen der Monatsgrenze sperrt die App bis zum Monatswechsel."
          : "Erweiterter Modus mit Live-Verkehr und Alternativrouten; kann Kosten verursachen."}
        {health.cost_mode === "free" && health.daily_fraction > 0 && (
          <>
            {" "}
            Pro Tag ist höchstens {Math.round(health.daily_fraction * 100)} % des Monatskontingents
            nutzbar.
          </>
        )}
      </p>
      <ul className="flex flex-col gap-2.5">
        {Object.entries(health.usage).map(([key, c]) => {
          const share = c.limit > 0 ? Math.min(1, c.used / c.limit) : 1;
          return (
            <li key={key} className="text-xs text-fg-muted">
              <div className="mb-1 flex justify-between gap-2">
                <span>{USAGE_LABELS[key] ?? key}</span>
                <span className="shrink-0 whitespace-nowrap tabular-nums">
                  {formatInt(c.used)} / {formatInt(c.limit)}
                </span>
              </div>
              <div
                className="h-1.5 overflow-hidden rounded-full bg-surface-3"
                role="progressbar"
                aria-label={`${USAGE_LABELS[key] ?? key} diesen Monat`}
                aria-valuemin={0}
                aria-valuemax={c.limit}
                aria-valuenow={c.used}
              >
                <div
                  className={`h-full rounded-full ${share >= 0.9 ? "bg-bad" : "bg-accent"}`}
                  style={{ width: `${share * 100}%` }}
                />
              </div>
              {c.today_limit != null && (
                <p className="mt-0.5 text-right text-[10px] text-fg-subtle tabular-nums">
                  heute: {formatInt(c.today ?? 0)} / {formatInt(c.today_limit)}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

function DashboardContent({
  mapsApiKey,
  mapId,
  health,
  password,
  onPasswordChange,
  onUsageChanged,
  prefill,
}: ContentProps) {
  const [stops, setStops] = useState<StopInput[]>(() =>
    prefill ? stopsFromPrefill(prefill) : INITIAL_STOPS,
  );
  const [roundTrip, setRoundTrip] = useState(false);
  const [bulkService, setBulkService] = useState(DEFAULT_SERVICE);
  const [settings, setSettings] = useState<CostSettings>({
    consumption: 7.5,
    fuelPrice: 1.75,
    hourlyWage: 25,
    emissionType: "GASOLINE",
  });
  const [mode, setMode] = useState<OptimizationMode>("TOTAL_COST");
  const [timeSettings, setTimeSettings] = useState<TimeSettings>({
    startTime: prefill?.startTime ?? "",
    breaksEnabled: true,
    maxShiftHours: 10,
    timeProfileEnabled: true,
  });
  const [result, setResult] = useState<OptimizeResponse | null>(null);
  const [resultRoundTrip, setResultRoundTrip] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState(false);
  const [googleMapFailed, setGoogleMapFailed] = useState(false);
  const nextId = useRef((prefill?.stops.length ?? INITIAL_STOPS.length) + 1);
  const passwordRequired = health?.password_required ?? false;
  const maxStops = health?.max_stops ?? FALLBACK_MAX_STOPS;
  const googleMapEnabled = health?.cost_mode === "full" && Boolean(mapsApiKey);

  // Google ruft gm_authFailure auf, wenn der Browserschlüssel ungültig oder nicht
  // freigeschaltet ist; dann auf die OpenStreetMap-Karte ausweichen.
  useEffect(() => {
    if (!mapsApiKey) return;
    const w = window as Window & { gm_authFailure?: () => void };
    w.gm_authFailure = () => setGoogleMapFailed(true);
    return () => {
      delete w.gm_authFailure;
    };
  }, [mapsApiKey]);

  const addStop = () => {
    if (stops.length >= maxStops) return;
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

  const windowsValid = stops.every(
    (s) => !(s.windowStart && s.windowEnd && s.windowStart >= s.windowEnd),
  );
  const shiftValid =
    !Number.isFinite(timeSettings.maxShiftHours) ||
    (timeSettings.maxShiftHours >= 1 && timeSettings.maxShiftHours <= 24);
  const settingsValid = [settings.consumption, settings.fuelPrice, settings.hourlyWage].every(
    (v) => Number.isFinite(v) && v >= 0,
  );
  const filled = stops.filter((s) => s.address.trim()).length;
  const canSubmit =
    !loading &&
    settingsValid &&
    windowsValid &&
    shiftValid &&
    filled === stops.length &&
    stops.length >= 2 &&
    stops.length + (roundTrip ? 1 : 0) <= maxStops &&
    (!passwordRequired || password.length > 0);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    setLoading(true);
    setError(null);
    try {
      if (passwordRequired && !(await checkPassword(password))) {
        setPasswordError(true);
        storePassword("");
        throw new Error("Zugangspasswort ist falsch.");
      }
      setPasswordError(false);
      if (passwordRequired) storePassword(password);
      const response = await optimizeRoute(
        buildRequest(stops, roundTrip, settings, mode, timeSettings),
        passwordRequired ? password : undefined,
      );
      setResult(response);
      setResultRoundTrip(roundTrip);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
      onUsageChanged();
    }
  };

  const primary = result?.primary_route;
  const alt = result?.alternative_route;

  return (
    <div className="grid w-full gap-4 px-4 pb-8 sm:px-6 lg:grid-cols-[minmax(380px,460px)_1fr]">
      {/* Eingabebereich */}
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        {prefill && (
          <p
            role="status"
            className="rounded-xl border border-violet/40 bg-violet-soft px-3 py-2 text-xs text-fg-muted"
          >
            <strong className="text-fg">Tour {prefill.tourNumber}</strong> aus dem Dashboard
            übernommen (Demodaten): Stopps, Standzeiten und Zeitfenster; Start am nächsten Termin
            der geplanten Abfahrtszeit. Die Berechnung startet erst mit „Route optimieren“.
          </p>
        )}
        {passwordRequired && (
          <Panel>
            <label className="flex flex-col gap-1 text-xs text-fg-muted">
              Zugangspasswort
              <input
                type="password"
                autoComplete="current-password"
                value={password}
                aria-invalid={passwordError}
                onChange={(e) => {
                  onPasswordChange(e.target.value);
                  setPasswordError(false);
                }}
                className={`rounded-md border bg-surface px-2.5 py-1.5 text-sm text-fg focus:ring-2 focus:ring-accent/30 focus:outline-none ${
                  passwordError ? "border-bad" : "border-line-strong focus:border-accent"
                }`}
              />
              <span className="text-[11px] text-fg-subtle">
                Wird für Adressvorschläge und die Optimierung benötigt.
              </span>
            </label>
          </Panel>
        )}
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
              disabled={stops.length + (roundTrip ? 1 : 0) >= maxStops}
              className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-sm font-medium text-fg-muted hover:bg-surface-2 disabled:opacity-40"
            >
              + Zwischenstopp
            </button>
            <label className="ml-auto flex items-center gap-2 text-sm text-fg-muted">
              <input
                type="checkbox"
                checked={roundTrip}
                onChange={(e) => setRoundTrip(e.target.checked)}
                className="h-4 w-4 rounded border-line-strong accent-accent"
              />
              Rundtour (zurück zum Start)
            </label>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
            <label className="flex items-center gap-1 text-sm text-fg-muted">
              <input
                type="number"
                min={0}
                max={1440}
                value={bulkService}
                aria-label="Aufenthaltsdauer für alle Zwischenstopps in Minuten"
                onChange={(e) => setBulkService(Math.max(0, e.target.valueAsNumber || 0))}
                className="w-16 rounded-md border border-line-strong px-1.5 py-1.5 text-right text-sm text-fg"
              />
              min
            </label>
            <button
              type="button"
              onClick={applyBulkService}
              className="rounded-md bg-surface-2 px-3 py-1.5 text-sm font-medium text-fg-muted hover:bg-surface-3"
            >
              Aufenthaltsdauer für alle Zwischenstopps übernehmen
            </button>
          </div>
          <p className="mt-2 text-xs text-fg-subtle">
            Reihenfolge per Ziehen am Griff ändern. Erster Eintrag = Start
            {roundTrip ? ", Ziel = Start" : ", letzter Eintrag = Ziel"}; optimiert werden die
            Zwischenstopps. Höchstens {maxStops} Stopps
            {roundTrip ? " (Rückkehr zum Start zählt mit)" : ""}.
          </p>
        </Panel>

        <Panel>
          <CostSettingsPanel value={settings} onChange={setSettings} />
        </Panel>

        <Panel>
          <TimeSettingsPanel value={timeSettings} onChange={setTimeSettings} />
        </Panel>

        <Panel>
          <ModeToggle value={mode} onChange={setMode} />
          <button
            type="submit"
            disabled={!canSubmit}
            className="mt-4 w-full rounded-lg bg-accent px-4 py-2.5 text-sm font-semibold text-on-accent shadow-sm hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-surface-3 disabled:text-fg-subtle"
          >
            {loading ? "Optimiere …" : "Route optimieren"}
          </button>
          {filled < stops.length && (
            <p className="mt-2 text-xs text-fg-subtle">Bitte alle Adressfelder ausfüllen.</p>
          )}
          {error && (
            <p role="alert" className="mt-3 rounded-md bg-bad-soft px-3 py-2 text-sm text-bad">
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
          <div className="rounded-xl border border-dashed border-line-strong bg-surface p-6 text-sm text-fg-subtle">
            Adressen eingeben und „Route optimieren“ wählen. Hier erscheinen danach Fahrzeit,
            Einsatzzeit, Kilometer, Kosten und die Ersparnis gegenüber der eingegebenen Reihenfolge.
          </div>
        )}

        {result && result.warnings.length > 0 && (
          <ul className="rounded-lg bg-warn-soft px-4 py-2 text-xs text-warn">
            {result.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}

        <div className="grid min-h-0 flex-1 gap-4 xl:grid-cols-[1fr_300px]">
          <div className="min-h-[440px]">
            {googleMapEnabled && !googleMapFailed ? (
              <RouteMap result={result} roundTrip={resultRoundTrip} mapId={mapId} />
            ) : (
              <OsmRouteMap
                result={result}
                roundTrip={resultRoundTrip}
                note={
                  googleMapFailed
                    ? "Google-Karte nicht verfügbar (Browserschlüssel ungültig) – Karte: OpenStreetMap."
                    : health?.cost_mode === "full"
                      ? "Karte: OpenStreetMap – für die Google-Karte MAPS_BROWSER_API_KEY setzen."
                      : "Kostenfreie Karte: OpenStreetMap"
                }
              />
            )}
          </div>

          <aside className="flex flex-col gap-3">
            {result && (
              <>
                <Panel title="Optimierte Reihenfolge">
                  <ScheduleList result={result} />
                </Panel>

                {primary && (
                  <Panel title={alt ? "Routenvarianten (Google)" : "Route (Google)"}>
                    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-fg-muted">
                      <dt className="font-medium text-accent-text">Hauptroute</dt>
                      <dd className="tabular-nums">
                        {formatKm(primary.distance_km)} · {formatDuration(primary.driving_minutes)}
                        {primary.fuel_liters_estimate != null && (
                          <span className="block text-fg-subtle">
                            ≈ {formatLiters(primary.fuel_liters_estimate)} Kraftstoff
                          </span>
                        )}
                      </dd>
                      {alt && alt.differs_from_primary && (
                        <>
                          <dt className="font-medium text-good">{alt.label}</dt>
                          <dd className="tabular-nums">
                            {formatKm(alt.distance_km)} · {formatDuration(alt.driving_minutes)}
                            {alt.fuel_liters_estimate != null && (
                              <span className="block text-fg-subtle">
                                ≈ {formatLiters(alt.fuel_liters_estimate)} Kraftstoff
                              </span>
                            )}
                          </dd>
                        </>
                      )}
                    </dl>
                    {alt && !alt.differs_from_primary && (
                      <p className="mt-2 text-xs text-fg-subtle">
                        Google liefert keine von der Hauptroute abweichende Alternative.
                      </p>
                    )}
                    {primary.fuel_liters_estimate != null && (
                      <p className="mt-2 text-[11px] text-fg-subtle">
                        Verbrauchsschätzung (≈) durch Google, unabhängig vom eingegebenen Verbrauch.
                      </p>
                    )}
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
                        className="rounded-lg bg-inverse px-4 py-2.5 text-center text-sm font-semibold text-inverse-fg hover:bg-inverse-hover"
                      >
                        In Google Maps öffnen
                        {result.google_maps_urls.length > 1 &&
                          ` (Teil ${i + 1}/${result.google_maps_urls.length})`}
                      </a>
                    ))}
                  </div>
                )}
              </>
            )}
            {health && <UsagePanel health={health} />}
          </aside>
        </div>
      </div>
    </div>
  );
}

export function Dashboard({ mapsApiKey, mapId }: DashboardProps) {
  const [health, setHealth] = useState<Health | null>(null);
  const [password, setPassword] = useState("");
  // Übergabe aus dem TMS (Tourenplanung?tour=<id>); ohne Parameter Standardeingabe
  const prefill = usePrefill(useSearchParams().get("tour"));

  const refreshHealth = useCallback(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => {
        /* Fehler zeigt sich spätestens beim Optimieren */
      });
  }, []);

  // Konfiguration (Kostenmodus, Stopp-Grenze, Passwortpflicht) beim Laden abrufen
  useEffect(() => {
    let active = true;
    fetchHealth()
      .then((h) => {
        if (!active) return;
        setHealth(h);
        if (h.password_required) setPassword(readStoredPassword());
      })
      .catch(() => {
        /* Fehler zeigt sich spätestens beim Optimieren */
      });
    return () => {
      active = false;
    };
  }, []);

  const content = (
    <AccessContext value={password}>
      <DashboardContent
        key={prefill?.tourId ?? "default"}
        prefill={prefill}
        mapsApiKey={mapsApiKey}
        mapId={mapId}
        health={health}
        password={password}
        onPasswordChange={setPassword}
        onUsageChanged={refreshHealth}
      />
    </AccessContext>
  );

  // Google Maps JavaScript nur im erweiterten Modus laden (im Kostenlos-Modus: OpenStreetMap)
  if (health?.cost_mode !== "full" || !mapsApiKey) return content;
  return (
    <APIProvider apiKey={mapsApiKey} language="de" region="DE">
      {content}
    </APIProvider>
  );
}
