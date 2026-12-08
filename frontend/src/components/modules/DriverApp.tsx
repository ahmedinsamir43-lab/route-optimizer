"use client";

import {
  AlertTriangle,
  ArrowLeft,
  Download,
  FlaskConical,
  Link2,
  Loader2,
  LocateFixed,
  LogIn,
  ListOrdered,
  LogOut,
  Map as MapIcon,
  MapPin,
  MessageSquare,
  Navigation,
  PackageCheck,
  PackageX,
  Phone,
  Play,
  RefreshCw,
  Satellite,
  Truck,
  WifiOff,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { DriverMap } from "@/components/tms/DriverMap";
import { DutyPanel } from "@/components/tms/DutyPanel";
import { MessageThread } from "@/components/tms/Messages";
import { Button, Field, Input, Select, Textarea } from "@/components/ui/Form";
import { Dialog } from "@/components/ui/Overlay";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { statusLabel } from "@/i18n";
import { enc } from "@/lib/tms/api";
import { fmt } from "@/lib/tms/format";
import { useCachedResource, useResource, useToast } from "@/lib/tms/hooks";
import { STOP_STATUS, joinAddress } from "@/lib/tms/labels";
import { readShare, setTourTracking, useLocationSharing } from "@/lib/tms/location";
import { BackgroundGeolocation, isNativeApp, useNativeApp } from "@/lib/tms/native";
import { geoUrl, isAndroid, navigationUrl, routeUrl } from "@/lib/tms/navigation";
import {
  type PendingOp,
  applyPending,
  clearRejected,
  configureOutbox,
  flush,
  queuePosition,
  submit,
  useOutbox,
} from "@/lib/tms/outbox";
import { useSession } from "@/lib/tms/session";
import type { DriverRow, DriverStop, DriverTour, Meta } from "@/lib/tms/types";

const INCIDENT_KINDS = [
  { value: "delay", label: "Verzögerung (Stau, Wartezeit)" },
  { value: "access", label: "Kein Zugang / Empfänger nicht erreichbar" },
  { value: "damage", label: "Ware beschädigt" },
  { value: "breakdown", label: "Fahrzeugpanne" },
  { value: "accident", label: "Unfall" },
  { value: "other", label: "Sonstiges" },
];

/** Übertragungstakt bei eingeschalteter Standortübertragung (Bildschirm an bzw. Android-App) */
const POSITION_INTERVAL_MS = 30_000;
/** kleinster Abstand zweier Sendungen (Toleranz für Timer-Ungenauigkeit) */
const MIN_SEND_GAP_MS = 25_000;

function haversine(a: [number, number], b: [number, number]) {
  const R = 6371;
  const dLat = ((b[0] - a[0]) * Math.PI) / 180;
  const dLng = ((b[1] - a[1]) * Math.PI) / 180;
  const s =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((a[0] * Math.PI) / 180) * Math.cos((b[0] * Math.PI) / 180) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}

/** Standortübertragung: echtes GPS des Geräts oder Simulator (Demo); über den Offline-Puffer. */
type TrackingMode = "off" | "device" | "simulator";

/** Gewählte Standortübertragung je Tour (bleibt nach Neustart der App erhalten). */
function readTrackingMode(key: string | null): TrackingMode {
  if (!key) return "off";
  try {
    const v = localStorage.getItem(key);
    return v === "device" || v === "simulator" ? v : "off";
  } catch {
    return "off";
  }
}

function useTracking(tour: DriverTour | null, query: string, onSent: (msg: string) => void) {
  const storageKey = tour ? `tms:tracking:${tour.id}` : null;
  const [stored, setStored] = useState<{ key: string | null; mode: TrackingMode }>(() => ({
    key: storageKey,
    mode: readTrackingMode(storageKey),
  }));
  const mode = stored.key === storageKey ? stored.mode : readTrackingMode(storageKey);
  const setMode = useCallback(
    (next: TrackingMode) => {
      setStored({ key: storageKey, mode: next });
      if (!storageKey) return;
      try {
        if (next === "off") localStorage.removeItem(storageKey);
        else localStorage.setItem(storageKey, next);
      } catch {
        /* Speicher nicht verfügbar: Wahl gilt nur bis zum Neustart */
      }
    },
    [storageKey],
  );
  const [last, setLast] = useState<string | null>(null);
  const [position, setPosition] = useState<[number, number] | null>(null);
  // Diagnose: letzter Standort des Geräts (auch wenn noch nicht gesendet) und letzter Fehler
  const [fix, setFix] = useState<GpsFix | null>(null);
  const [gpsError, setGpsError] = useState<string | null>(null);
  const simPos = useRef<[number, number] | null>(null);
  const lastSent = useRef(0);
  const lastShown = useRef(0);
  // Nach Tourende wird nichts mehr übertragen (Datensparsamkeit)
  const tourId =
    tour && !["completed", "cancelled", "aborted"].includes(tour.status) ? tour.id : undefined;
  const nextStop = tour?.stops.find((s) => s.exec_status === "open" || s.exec_status === "arrived");
  const lastDone = tour
    ? [...tour.stops].reverse().find((s) => s.exec_status === "done" || s.exec_status === "failed")
    : undefined;
  const target = nextStop ? ([nextStop.lat, nextStop.lng] as [number, number]) : null;
  const origin = lastDone ?? tour?.stops[0];
  const originPos = origin ? ([origin.lat, origin.lng] as [number, number]) : null;
  const simTarget = mode === "simulator" && target ? `${target[0]},${target[1]}` : "";

  useEffect(() => {
    // Standortfreigabe (Gerätestandort) pausiert, solange die Tour selbst überträgt
    if (mode === "off" || !tourId) return;
    setTourTracking(true);
    return () => setTourTracking(false);
  }, [mode, tourId]);

  useEffect(() => {
    if (mode === "off" || !tourId) return;
    const path = `driver/tours/${tourId}/positions${query}`;
    const handle = (
      lat: number,
      lng: number,
      source: "driver_app" | "simulator",
      accuracy?: number,
    ) => {
      const now = Date.now();
      if (now - lastShown.current >= 3_000) {
        lastShown.current = now;
        setPosition([lat, lng]);
        setFix({ at: new Date(now).toISOString(), accuracy: accuracy ?? null, source });
        setGpsError(null);
      }
      if (now - lastSent.current < MIN_SEND_GAP_MS) return;
      lastSent.current = now;
      const at = new Date(now).toISOString();
      queuePosition(
        tourId,
        path,
        {
          lat: Number(lat.toFixed(5)),
          lng: Number(lng.toFixed(5)),
          accuracy_m: accuracy ?? null,
          at,
        },
        source,
      );
      setLast(at);
    };
    if (mode === "device" && isNativeApp()) {
      // Android-App: Vordergrunddienst, Positionen auch bei gesperrtem Bildschirm
      let watcher: string | null = null;
      let stopped = false;
      BackgroundGeolocation.addWatcher(
        {
          backgroundTitle: "Tour läuft – Standort wird übertragen",
          backgroundMessage: "Nur während der Tour; Beenden über „Standortübertragung: Aus“.",
          requestPermissions: true,
          stale: false,
          // auch im Stillstand laufend Positionen liefern; gesendet wird höchstens alle 30 s
          distanceFilter: 0,
        },
        (loc, err) => {
          if (err) {
            setGpsError(`${err.code ?? "Fehler"}: ${err.message}`);
            onSent(
              err.code === "NOT_AUTHORIZED"
                ? "Standortberechtigung fehlt. Bitte in den App-Einstellungen „Immer zulassen“ wählen."
                : `Standort nicht verfügbar: ${err.message}`,
            );
            if (err.code === "NOT_AUTHORIZED") void BackgroundGeolocation.openSettings();
            setMode("off");
            return;
          }
          if (!loc) return;
          handle(loc.latitude, loc.longitude, "driver_app", loc.accuracy);
        },
      ).then(
        (id) => {
          if (stopped) void BackgroundGeolocation.removeWatcher({ id });
          else watcher = id;
        },
        (e: unknown) => {
          setGpsError(e instanceof Error ? e.message : String(e));
          onSent(`Hintergrund-GPS nicht verfügbar: ${e instanceof Error ? e.message : String(e)}`);
          setMode("off");
        },
      );
      return () => {
        stopped = true;
        if (watcher) void BackgroundGeolocation.removeWatcher({ id: watcher });
      };
    }
    if (mode === "device") {
      if (!("geolocation" in navigator)) return;
      // watchPosition meldet nur bei Bewegung zuverlässig; zusätzlich alle 30 s aktiv abfragen,
      // damit die Disposition auch im Stillstand eine aktuelle Position erhält
      const poll = () =>
        navigator.geolocation.getCurrentPosition(
          (p) => handle(p.coords.latitude, p.coords.longitude, "driver_app", p.coords.accuracy),
          () => undefined,
          { enableHighAccuracy: true, maximumAge: 10_000, timeout: 20_000 },
        );
      const timer = window.setInterval(poll, POSITION_INTERVAL_MS);
      const onVisible = () => {
        if (document.visibilityState !== "visible") return;
        lastSent.current = 0; // nach dem Entsperren sofort senden
        poll();
      };
      document.addEventListener("visibilitychange", onVisible);
      const id = navigator.geolocation.watchPosition(
        (p) => handle(p.coords.latitude, p.coords.longitude, "driver_app", p.coords.accuracy),
        (err) => {
          setGpsError(`${GEO_ERRORS[err.code] ?? "Fehler"}: ${err.message}`);
          if (err.code === err.PERMISSION_DENIED) {
            onSent(
              "Standortfreigabe verweigert. Bitte in den Browser- bzw. Handy-Einstellungen den Standort für diese Seite erlauben.",
            );
            setMode("off");
            return;
          }
          // Kein Fix (z. B. in Gebäuden): Beobachtung läuft weiter
          onSent(`GPS-Signal noch nicht verfügbar (${err.message}) – es wird weiter versucht.`);
        },
        { enableHighAccuracy: true, maximumAge: 15_000, timeout: 30_000 },
      );
      return () => {
        navigator.geolocation.clearWatch(id);
        window.clearInterval(timer);
        document.removeEventListener("visibilitychange", onVisible);
      };
    }
    // Simulator: bewegt sich schrittweise auf den nächsten offenen Stopp zu
    const tick = () => {
      if (!target) return;
      const cur = simPos.current ?? originPos ?? target;
      const dist = haversine(cur, target);
      const f = dist < 0.3 ? 1 : Math.min(1, 1.5 / dist); // ~1,5 km je Schritt
      const next: [number, number] = [
        cur[0] + (target[0] - cur[0]) * f,
        cur[1] + (target[1] - cur[1]) * f,
      ];
      simPos.current = next;
      lastSent.current = 0;
      handle(next[0], next[1], "simulator");
    };
    tick();
    const id = window.setInterval(tick, 10_000);
    return () => window.clearInterval(id);
    // Ziel/Ursprung über Stopp-Koordinaten; Neustart nur bei Moduswechsel bzw. (Simulator) neuem Ziel
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, tourId, query, simTarget, setMode]);

  return {
    mode,
    setMode,
    last,
    position: mode === "off" ? null : position,
    fix: mode === "off" ? null : fix,
    gpsError: mode === "off" ? null : gpsError,
  };
}

interface GpsFix {
  at: string;
  accuracy: number | null;
  source: "driver_app" | "simulator";
}

const GEO_ERRORS: Record<number, string> = {
  1: "Keine Berechtigung",
  2: "Position nicht ermittelbar",
  3: "Zeitüberschreitung",
};

const PERMISSION_LABEL: Record<string, string> = {
  granted: "erteilt",
  denied: "verweigert",
  prompt: "noch nicht gefragt",
};

/**
 * GPS-Diagnose: Berechtigung, letzter Standort, Übertragung an die Disposition. Hilft beim
 * Eingrenzen, warum die Live-Karte keine Position zeigt (Gerät, Netz oder Server).
 */
function GpsDiagnostics({
  fix,
  gpsError,
  tourId,
  native,
}: {
  fix: GpsFix | null;
  gpsError: string | null;
  tourId: string;
  native: boolean;
}) {
  const outbox = useOutbox();
  const [permission, setPermission] = useState<string>("unbekannt");
  useEffect(() => {
    if (native || !navigator.permissions?.query) return;
    let status: PermissionStatus | null = null;
    const update = () => status && setPermission(PERMISSION_LABEL[status.state] ?? status.state);
    navigator.permissions
      .query({ name: "geolocation" })
      .then((s) => {
        status = s;
        update();
        s.addEventListener("change", update);
      })
      .catch(() => undefined);
    return () => status?.removeEventListener("change", update);
  }, [native]);
  const pending = outbox.items.reduce(
    (n, i) => n + (i.kind === "positions" && i.tourId === tourId ? i.points.length : 0),
    0,
  );
  const rejected = [...outbox.rejected].reverse().find((r) => r.label === "Positionsmeldungen");
  const rows: [string, string][] = [
    [
      "Berechtigung",
      native ? "über die Android-Einstellungen der App (Standort: „Immer zulassen“)" : permission,
    ],
    [
      "Sichere Verbindung",
      typeof window !== "undefined" && window.isSecureContext ? "ja" : "nein (GPS gesperrt)",
    ],
    [
      "Letzter Standort",
      fix
        ? `${fmt.clock(fix.at)}${fix.accuracy !== null ? ` · ±${Math.round(fix.accuracy)} m` : ""}${fix.source === "simulator" ? " (simuliert)" : ""}`
        : "noch keiner empfangen",
    ],
    ["Übertragen", outbox.lastSync ? `zuletzt ${fmt.clock(outbox.lastSync)}` : "noch nichts"],
    ["Ausstehend", `${pending} Position(en)${outbox.online ? "" : " · offline"}`],
  ];
  if (gpsError) rows.push(["GPS-Fehler", gpsError]);
  if (rejected) rows.push(["Abgelehnt", `${fmt.clock(rejected.at)} · ${rejected.message}`]);
  return (
    <details className="rounded-xl border border-line px-3 py-2 text-[11px]">
      <summary className="cursor-pointer text-fg-muted">GPS-Diagnose</summary>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-fg-subtle">{k}</dt>
            <dd className={k === "GPS-Fehler" || k === "Abgelehnt" ? "text-bad-text" : "text-fg"}>
              {v}
            </dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function StopCard({
  stop,
  current,
  canAct,
  busy,
  onArrive,
  onComplete,
  onFail,
  onDepart,
}: {
  stop: DriverStop;
  current: boolean;
  canAct: boolean;
  busy: string | null;
  onArrive: () => void;
  onComplete: () => void;
  onFail: () => void;
  /** Nicht-Zustellstopps (Depot, Umladen) ohne Dialog abschließen. */
  onDepart: () => void;
}) {
  const st = STOP_STATUS[stop.exec_status] ?? STOP_STATUS.open;
  const isDelivery = stop.kind === "delivery";
  const late =
    stop.window_end && stop.eta && stop.eta > stop.window_end && stop.exec_status === "open";
  return (
    <li
      id={`stopp-${stop.id}`}
      className={`scroll-mt-4 rounded-2xl border p-4 ${current ? "border-accent bg-accent-soft/30" : "border-line bg-surface"}`}
    >
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-fg">
            {isDelivery
              ? (stop.customer ?? stop.name)
              : stop.kind === "transfer"
                ? `Umladen: ${stop.name}`
                : stop.name}
            {isDelivery && (
              <Pill tone={late ? "bad" : st.tone}>{late ? "verspätet" : st.label}</Pill>
            )}
          </p>
          <p className="mt-0.5 text-xs text-fg-muted">{joinAddress(stop.address, stop.city)}</p>
          <p className="mt-1 text-xs text-fg-subtle tabular-nums">
            Plan {fmt.clock(stop.planned_arrival)}
            {stop.eta && stop.exec_status === "open" && <> · ETA {fmt.clock(stop.eta)}</>}
            {stop.window_start && stop.window_end && (
              <>
                {" "}
                · Fenster {fmt.clock(stop.window_start)}–{fmt.clock(stop.window_end)}
              </>
            )}
            {stop.actual_arrival && <> · an {fmt.clock(stop.actual_arrival)}</>}
            {stop.actual_departure && <> · ab {fmt.clock(stop.actual_departure)}</>}
          </p>
          {isDelivery && (
            <p className="mt-1 text-xs text-fg-muted">
              {stop.order_number} · {stop.pallets} Pal. · {fmt.int(stop.weight_kg ?? 0)} kg
              {stop.reference && ` · Ref. ${stop.reference}`}
            </p>
          )}
          {stop.requirements.length > 0 && (
            <p className="mt-1 text-xs text-warn-text">{stop.requirements.join(" · ")}</p>
          )}
          {stop.notes && <p className="mt-1 text-xs text-fg-muted">Hinweis: {stop.notes}</p>}
          {stop.pod_name && (
            <p className="mt-1 text-xs text-good-text">Empfangen von {stop.pod_name}</p>
          )}
          {stop.exec_note && <p className="mt-1 text-xs text-fg-subtle">{stop.exec_note}</p>}
        </div>
        <a
          href={navigationUrl(stop)}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Navigation zu ${stop.customer ?? stop.name} starten`}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-line text-fg-muted hover:bg-surface-2"
        >
          <Navigation className="h-4 w-4" aria-hidden />
        </a>
      </div>
      {current && isDelivery && canAct && (
        <div className="mt-3 grid grid-cols-2 gap-2">
          {stop.exec_status === "open" ? (
            <Button
              variant="primary"
              icon={MapPin}
              className="col-span-2 h-11"
              busy={busy === "arrive"}
              onClick={onArrive}
            >
              Angekommen
            </Button>
          ) : (
            <>
              <Button
                variant="primary"
                icon={PackageCheck}
                className="h-11"
                busy={busy === "complete"}
                onClick={onComplete}
              >
                Zugestellt
              </Button>
              <Button icon={PackageX} className="h-11" busy={busy === "fail"} onClick={onFail}>
                Nicht zugestellt
              </Button>
            </>
          )}
          {stop.contact && (
            <a
              href={`tel:${stop.contact}`}
              className="col-span-2 inline-flex items-center justify-center gap-1.5 text-xs text-accent-text"
            >
              <Phone className="h-3.5 w-3.5" aria-hidden /> Empfänger anrufen
            </a>
          )}
        </div>
      )}
      {current && !isDelivery && canAct && (
        <div className="mt-3">
          {stop.kind === "depot_start" ? (
            <Button
              variant="primary"
              icon={Truck}
              className="h-11 w-full"
              busy={busy === "depart"}
              onClick={onDepart}
            >
              Abfahrt vom Depot
            </Button>
          ) : stop.kind === "depot_end" ? (
            <Button
              variant="primary"
              icon={PackageCheck}
              className="h-11 w-full"
              busy={busy === "depart"}
              onClick={onDepart}
            >
              Am Depot angekommen – Tour abschließen
            </Button>
          ) : stop.exec_status === "open" ? (
            <Button
              variant="primary"
              icon={MapPin}
              className="h-11 w-full"
              busy={busy === "arrive"}
              onClick={onArrive}
            >
              Angekommen
            </Button>
          ) : (
            <Button
              variant="primary"
              icon={PackageCheck}
              className="h-11 w-full"
              busy={busy === "depart"}
              onClick={onDepart}
            >
              Umladung erledigt
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

/** Verbindungs- und Übertragungsstatus des Offline-Puffers. */
function SyncBanner({ stale, updatedAt }: { stale: boolean; updatedAt: string | null }) {
  const outbox = useOutbox();
  const pending = outbox.items.reduce((n, i) => n + (i.kind === "positions" ? 0 : 1), 0);
  const points = outbox.items.reduce(
    (n, i) => n + (i.kind === "positions" ? i.points.length : 0),
    0,
  );
  if (!pending && !points && !stale && !outbox.rejected.length && outbox.online) return null;
  const offline = !outbox.online || stale;
  return (
    <div
      role="status"
      className={`flex flex-col gap-1 rounded-xl border px-3 py-2 text-xs ${offline ? "border-warn/40 bg-warn-soft text-warn-text" : "border-line bg-surface-2/60 text-fg-muted"}`}
    >
      <p className="flex items-center gap-1.5 font-medium">
        {offline ? (
          <WifiOff className="h-3.5 w-3.5" aria-hidden />
        ) : (
          <RefreshCw
            className={`h-3.5 w-3.5 ${outbox.syncing ? "animate-spin" : ""}`}
            aria-hidden
          />
        )}
        {offline
          ? "Keine Verbindung"
          : pending > 0 || points > 0
            ? "Übertragung läuft"
            : "Hinweis zur Übertragung"}
        {(pending > 0 || points > 0) &&
          ` – ${[
            pending ? `${pending} ${pending === 1 ? "Meldung" : "Meldungen"}` : "",
            points ? `${points} ${points === 1 ? "Position" : "Positionen"}` : "",
          ]
            .filter(Boolean)
            .join(" und ")} ${pending + points === 1 ? "wird" : "werden"} automatisch nachgesendet`}
      </p>
      {stale && updatedAt && (
        <p>
          Angezeigt: Stand {fmt.clock(updatedAt)}. Ihre Rückmeldungen sind auf dem Gerät
          gespeichert.
        </p>
      )}
      {(pending > 0 || points > 0) && (
        <button
          type="button"
          onClick={() => void flush()}
          className="self-start font-medium underline underline-offset-2"
        >
          Jetzt erneut senden
        </button>
      )}
      {outbox.rejected.map((r) => (
        <p key={r.at + r.label} className="text-bad-text">
          Nicht übernommen ({r.label}): {r.message}
        </p>
      ))}
      {outbox.rejected.length > 0 && (
        <button
          type="button"
          onClick={clearRejected}
          className="self-start text-[11px] underline underline-offset-2"
        >
          Hinweise ausblenden
        </button>
      )}
    </div>
  );
}

function TourView({
  tour,
  query,
  meta,
  scope,
  onBack,
  reload,
}: {
  tour: DriverTour;
  query: string;
  meta: Meta;
  scope: string;
  onBack: () => void;
  reload: () => void;
}) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [view, setView] = useState<"stops" | "map">("stops");
  const [dialog, setDialog] = useState<
    null | { kind: "complete" | "fail"; stop: DriverStop } | { kind: "incident" }
  >(null);
  const [pod, setPod] = useState("");
  const [text, setText] = useState("");
  const [incidentKind, setIncidentKind] = useState("delay");
  const [notice, setNotice] = useState<string | null>(null);
  const native = useNativeApp();
  const tracking = useTracking(tour, query, setNotice);
  const shared = readShare(scope || null) === "on";
  const chooseTracking = (m: TrackingMode) => {
    if (m === "device" && !("geolocation" in navigator) && !native) {
      setNotice("Dieses Gerät stellt keine Standortbestimmung bereit");
      return;
    }
    setNotice(null);
    tracking.setMode(m);
  };
  const started = Boolean(tour.started_at) || tour.phase === "in_progress";
  const finished = ["completed", "cancelled", "aborted"].includes(tour.status);
  // Aktueller Stopp: erster noch nicht abgeschlossener Stopp (inkl. Depotabfahrt und Rückkehr)
  const current = tour.stops.find((s) => s.exec_status === "open" || s.exec_status === "arrived");
  const done = tour.stops.filter(
    (s) => s.kind === "delivery" && ["done", "failed", "transferred"].includes(s.exec_status),
  ).length;
  const total = tour.stops.filter((s) => s.kind === "delivery").length;
  const remaining = tour.stops.filter((s) => s.exec_status === "open" && s.kind !== "depot_start");
  const nextTarget = current && current.exec_status === "arrived" ? remaining[0] : current;
  const fullRoute = routeUrl(remaining);
  const android = isAndroid();

  const send = async (
    key: string,
    path: string,
    body: Record<string, unknown>,
    op: PendingOp,
    label: string,
    success?: string,
  ) => {
    setBusy(key);
    const r = await submit(`driver/tours/${tour.id}/${path}${query}`, body, op, label);
    setBusy(null);
    if (r.status === "rejected") {
      toast("bad", r.message);
      reload();
      return false;
    }
    if (r.status === "queued") toast("good", `${label}: offline gespeichert, wird nachgesendet`);
    else if (success) toast("good", success);
    reload();
    return true;
  };

  const selectStop = useCallback((id: string) => {
    setView("stops");
    window.setTimeout(
      () => document.getElementById(`stopp-${id}`)?.scrollIntoView({ behavior: "smooth" }),
      50,
    );
  }, []);

  return (
    <div className="flex flex-col gap-4">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-1 self-start text-xs text-fg-muted hover:text-fg"
      >
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden /> Alle Touren
      </button>
      <section className="rounded-2xl border border-line bg-surface p-4 shadow-card">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold text-fg">{tour.number}</h2>
          <Pill
            tone={
              finished
                ? tour.status === "completed"
                  ? "good"
                  : "bad"
                : started
                  ? "accent"
                  : "idle"
            }
          >
            {statusLabel("tour", started && !finished ? "in_progress" : tour.status)}
          </Pill>
          {tour.simulated && <SimulatedBadge />}
        </div>
        <p className="mt-1 text-xs text-fg-muted">
          <Truck className="mr-1 inline h-3.5 w-3.5" aria-hidden />
          {tour.vehicle?.plate} ({tour.vehicle?.type}) · {tour.depot}
        </p>
        <div className="mt-3 grid grid-cols-3 gap-2 text-center text-xs">
          <div className="rounded-xl bg-surface-2/70 py-2">
            <p className="text-fg-subtle">Zustellungen</p>
            <p className="text-base font-semibold text-fg">
              {done}/{total}
            </p>
          </div>
          <div className="rounded-xl bg-surface-2/70 py-2">
            <p className="text-fg-subtle">Ende (ETA)</p>
            <p className="text-base font-semibold text-fg tabular-nums">
              {fmt.clock(tour.eta_end ?? tour.planned_end)}
            </p>
          </div>
          <div className="rounded-xl bg-surface-2/70 py-2">
            <p className="text-fg-subtle">Verzug</p>
            <p
              className={`text-base font-semibold tabular-nums ${tour.delay_minutes >= 15 ? "text-bad-text" : "text-fg"}`}
            >
              {Math.round(tour.delay_minutes)} min
            </p>
          </div>
        </div>
        {tour.notes && (
          <p className="mt-3 text-xs text-fg-muted">Hinweis der Disposition: {tour.notes}</p>
        )}

        {!started && !finished && (
          <Button
            variant="primary"
            icon={Play}
            className="mt-4 h-12 w-full text-base"
            busy={busy === "start"}
            onClick={() =>
              send(
                "start",
                "start",
                {},
                { type: "start", tourId: tour.id },
                "Tourstart",
                "Tour gestartet",
              )
            }
          >
            Tour starten
          </Button>
        )}

        {started && !finished && nextTarget && (
          <div className="mt-4 flex flex-col gap-2">
            <p className="text-xs text-fg-muted">
              Nächstes Ziel:{" "}
              <strong className="text-fg">
                {nextTarget.kind === "delivery"
                  ? (nextTarget.customer ?? nextTarget.name)
                  : nextTarget.name}
              </strong>
              , {joinAddress(nextTarget.address, nextTarget.city)}
            </p>
            <a
              href={navigationUrl(nextTarget)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-accent px-4 text-base font-semibold text-white shadow-card hover:bg-accent/90"
            >
              <Navigation className="h-5 w-5" aria-hidden /> Navigation starten
            </a>
            <div className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs">
              {android && (
                <a
                  href={geoUrl(nextTarget)}
                  className="text-accent-text underline-offset-2 hover:underline"
                >
                  Andere Navi-App wählen
                </a>
              )}
              {fullRoute && remaining.length > 1 && (
                <a
                  href={fullRoute}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-accent-text underline-offset-2 hover:underline"
                >
                  Restroute ({Math.min(10, remaining.length)} Ziele) in Google Maps
                </a>
              )}
            </div>
          </div>
        )}
      </section>

      {started && !finished && tracking.mode === "off" && (
        <div
          role="status"
          className={`flex items-center gap-3 rounded-xl border px-3 py-2.5 text-xs ${
            shared
              ? "border-line bg-surface text-fg-muted"
              : "border-warn/40 bg-warn-soft text-warn-text"
          }`}
        >
          <Satellite className="h-4 w-4 shrink-0" aria-hidden />
          <span className="flex-1">
            {shared
              ? "Ihr Standort wird über die Standortfreigabe alle 30 s übertragen, solange die App geöffnet ist. Für die Übertragung bei gesperrtem Bildschirm (Android-App) hier einschalten."
              : "Standortübertragung ist aus – die Disposition sieht Ihre Position nicht."}
          </span>
          <Button size="sm" variant="primary" onClick={() => chooseTracking("device")}>
            Einschalten
          </Button>
        </div>
      )}

      <SyncBanner stale={false} updatedAt={null} />

      {notice && (
        <p
          role="alert"
          className="rounded-xl border border-warn/40 bg-warn-soft px-3 py-2 text-xs text-warn-text"
        >
          {notice}
        </p>
      )}

      <div className="grid grid-cols-2 gap-1 rounded-xl bg-surface-2/70 p-1" role="tablist">
        {(
          [
            ["stops", "Stopps", ListOrdered],
            ["map", "Karte", MapIcon],
          ] as const
        ).map(([v, label, Icon]) => (
          <button
            key={v}
            type="button"
            role="tab"
            aria-selected={view === v}
            onClick={() => setView(v)}
            className={`inline-flex h-9 items-center justify-center gap-1.5 rounded-lg text-sm font-medium ${view === v ? "bg-surface text-fg shadow-card" : "text-fg-muted"}`}
          >
            <Icon className="h-4 w-4" aria-hidden /> {label}
          </button>
        ))}
      </div>

      {view === "map" ? (
        <DriverMap
          stops={tour.stops}
          currentId={current?.id ?? null}
          position={tracking.position}
          onSelectStop={selectStop}
        />
      ) : (
        <ol className="flex flex-col gap-2">
          {tour.stops.map((s) => (
            <StopCard
              key={s.id || s.sequence}
              stop={s}
              current={current?.id === s.id}
              canAct={started && !finished}
              busy={busy}
              onArrive={() =>
                send(
                  "arrive",
                  `stops/${enc(s.id)}/arrive`,
                  {},
                  { type: "arrive", tourId: tour.id, stopId: s.id },
                  "Ankunft",
                  "Ankunft gemeldet",
                )
              }
              onComplete={() => {
                setPod("");
                setText("");
                setDialog({ kind: "complete", stop: s });
              }}
              onFail={() => {
                setText("");
                setDialog({ kind: "fail", stop: s });
              }}
              onDepart={() =>
                send(
                  "depart",
                  `stops/${enc(s.id)}/complete`,
                  {},
                  { type: "complete", tourId: tour.id, stopId: s.id },
                  s.kind === "depot_start"
                    ? "Abfahrt"
                    : s.kind === "depot_end"
                      ? "Tourabschluss"
                      : "Umladung",
                  s.kind === "depot_start"
                    ? "Abfahrt gemeldet"
                    : s.kind === "depot_end"
                      ? "Tour abgeschlossen"
                      : "Erledigt gemeldet",
                )
              }
            />
          ))}
        </ol>
      )}

      {started && !finished && (
        <section className="flex flex-col gap-2 rounded-2xl border border-line bg-surface p-4">
          <p className="flex items-center gap-1.5 text-xs font-medium text-fg-muted">
            <Satellite className="h-3.5 w-3.5" aria-hidden /> Standortübertragung
          </p>
          <div className="grid grid-cols-3 gap-1.5">
            {(
              [
                ["off", "Aus"],
                ["device", native ? "GPS (Hintergrund)" : "Geräte-GPS"],
                ...(meta.simulated ? [["simulator", "Simulator"]] : []),
              ] as [typeof tracking.mode, string][]
            ).map(([m, l]) => (
              <button
                key={m}
                type="button"
                aria-pressed={tracking.mode === m}
                onClick={() => chooseTracking(m)}
                className={`rounded-xl border py-2 text-xs font-medium ${tracking.mode === m ? "border-accent bg-accent-soft text-accent-text" : "border-line text-fg-muted hover:bg-surface-2"}`}
              >
                {l}
              </button>
            ))}
          </div>
          <p className="text-[11px] text-fg-subtle">
            {tracking.mode === "off"
              ? "Es werden keine Standortdaten übertragen."
              : tracking.mode === "device"
                ? native
                  ? "Standort wird während der Tour alle 30 s übertragen – auch bei gesperrtem Bildschirm (Benachrichtigung sichtbar). Ohne Netz werden Positionen gespeichert und nachgesendet."
                  : "Standort wird während der Tour alle 30 s übertragen, solange die App geöffnet und der Bildschirm an ist. Für Übertragung bei gesperrtem Bildschirm die Android-App verwenden."
                : "Simulierte Positionen auf dem Weg zum nächsten Stopp (als simuliert gekennzeichnet)."}
            {tracking.last && ` Zuletzt erfasst ${fmt.clock(tracking.last)}.`}
          </p>
          {tracking.mode !== "off" && (
            <LocateFixed
              className="h-4 w-4 animate-pulse text-good-text"
              aria-label="Übertragung aktiv"
            />
          )}
          {tracking.mode !== "off" && (
            <GpsDiagnostics
              fix={tracking.fix}
              gpsError={tracking.gpsError}
              tourId={tour.id}
              native={native}
            />
          )}
        </section>
      )}

      <DutyPanel query={query} cacheKey={`tms-cache:duty:${scope}`} />

      {started && !finished && (
        <Button
          icon={AlertTriangle}
          className="h-11"
          onClick={() => {
            setText("");
            setDialog({ kind: "incident" });
          }}
        >
          Problem melden
        </Button>
      )}

      <Dialog
        open={dialog !== null}
        onClose={() => setDialog(null)}
        title={
          dialog?.kind === "complete"
            ? "Zustellung bestätigen"
            : dialog?.kind === "fail"
              ? "Zustellung nicht möglich"
              : "Problem an die Disposition melden"
        }
        footer={
          <>
            <Button onClick={() => setDialog(null)}>Abbrechen</Button>
            <Button
              variant={dialog?.kind === "complete" ? "primary" : "danger"}
              busy={busy === "dialog"}
              disabled={
                (dialog?.kind === "fail" || dialog?.kind === "incident") && text.trim().length < 2
              }
              onClick={async () => {
                if (!dialog) return;
                let ok;
                if (dialog.kind === "complete")
                  ok = await send(
                    "dialog",
                    `stops/${enc(dialog.stop.id)}/complete`,
                    { pod_name: pod || null, note: text || null },
                    { type: "complete", tourId: tour.id, stopId: dialog.stop.id, pod: pod || null },
                    "Zustellung",
                    "Zustellung bestätigt",
                  );
                else if (dialog.kind === "fail")
                  ok = await send(
                    "dialog",
                    `stops/${enc(dialog.stop.id)}/fail`,
                    { reason: text },
                    { type: "fail", tourId: tour.id, stopId: dialog.stop.id, reason: text },
                    "Nicht zugestellt",
                    "Als nicht zugestellt gemeldet",
                  );
                else
                  ok = await send(
                    "dialog",
                    "incident",
                    { kind: incidentKind, message: text },
                    { type: "incident", tourId: tour.id, kind: incidentKind },
                    "Meldung an die Disposition",
                    "Meldung an die Disposition gesendet",
                  );
                if (ok) setDialog(null);
              }}
            >
              {dialog?.kind === "complete" ? "Bestätigen" : "Senden"}
            </Button>
          </>
        }
      >
        <div className="flex flex-col gap-3">
          {dialog?.kind === "complete" && (
            <Field label="Empfangen von (Name)" hint="Zustellnachweis; optional">
              {(id) => (
                <Input
                  id={id}
                  value={pod}
                  maxLength={80}
                  onChange={(e) => setPod(e.target.value)}
                />
              )}
            </Field>
          )}
          {dialog?.kind === "incident" && (
            <Field label="Art">
              {(id) => (
                <Select
                  id={id}
                  value={incidentKind}
                  onChange={(e) => setIncidentKind(e.target.value)}
                  options={INCIDENT_KINDS}
                />
              )}
            </Field>
          )}
          <Field
            label={
              dialog?.kind === "complete"
                ? "Bemerkung (optional)"
                : dialog?.kind === "fail"
                  ? "Grund"
                  : "Beschreibung"
            }
            required={dialog?.kind !== "complete"}
          >
            {(id) => (
              <Textarea
                id={id}
                rows={3}
                value={text}
                maxLength={dialog?.kind === "incident" ? 500 : 300}
                onChange={(e) => setText(e.target.value)}
              />
            )}
          </Field>
          {dialog?.kind === "incident" && incidentKind === "breakdown" && (
            <p className="text-xs text-warn-text">
              Die Disposition wird sofort informiert. Die Tour bleibt bestehen: Nach der Behebung
              einfach weiterfahren und Ankunft bzw. Zustellung wie gewohnt melden.
            </p>
          )}
        </div>
      </Dialog>
    </div>
  );
}

/** Startbildschirm ohne Sitzung: Kopplungscode, Demo oder Anmeldung mit Benutzerkonto. */
/**
 * Kopplung aktiv: Standortfreigabe (Einwilligung direkt nach der Kopplung), Standortanfragen
 * der Disposition und Nachrichten. Gemeinsame Kurzabfrage ``driver/status`` alle 10 s.
 */
function DriverPresence({
  query,
  scope,
  isDriver,
}: {
  query: string;
  scope: string | null;
  isDriver: boolean;
}) {
  const status = useResource<{ unread: number; location_request: string | null }>(
    `driver/status${query}`,
    10_000,
  );
  const sharing = useLocationSharing(isDriver ? scope : null, isDriver);
  const request = isDriver ? (status.data?.location_request ?? null) : null;
  const handled = useRef<string | null>(null);
  const { sendNow, enabled } = sharing;
  const reload = status.reload;
  useEffect(() => {
    // Standortanfrage der Disposition bei erteilter Freigabe sofort beantworten
    if (!request || !enabled || handled.current === request) return;
    handled.current = request;
    const t = window.setTimeout(() => {
      sendNow(true);
      window.setTimeout(reload, 4_000);
    }, 0);
    return () => window.clearTimeout(t);
  }, [request, enabled, sendNow, reload]);
  const sendOnce = () => {
    sendNow(true);
    window.setTimeout(reload, 4_000);
  };

  return (
    <>
      {isDriver && sharing.choice === null && (
        <section className="flex flex-col gap-2 rounded-2xl border border-accent bg-accent-soft p-4">
          <p className="flex items-center gap-2 text-sm font-semibold text-fg">
            <LocateFixed className="h-4 w-4 text-accent-text" aria-hidden /> Standort für die
            Disposition freigeben?
          </p>
          <p className="text-xs text-fg-muted">
            {request ? "Die Disposition bittet um Ihren aktuellen Standort. " : ""}
            Bei Freigabe sendet die App sofort und danach alle 30 s Ihren Standort, solange sie
            geöffnet ist – auch ohne laufende Tour. Sie können die Freigabe jederzeit beenden.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" onClick={() => sharing.setChoice("on")}>
              <LocateFixed className="h-4 w-4" aria-hidden /> Standort teilen
            </Button>
            <Button size="sm" onClick={() => sharing.setChoice("off")}>
              Nicht jetzt
            </Button>
          </div>
        </section>
      )}
      {isDriver && sharing.choice === "off" && request && (
        <section className="flex flex-col gap-2 rounded-2xl border border-warn/40 bg-warn-soft p-4">
          <p className="text-sm font-semibold text-warn-text">
            Die Disposition bittet um Ihren aktuellen Standort.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" onClick={sendOnce} disabled={sharing.busy}>
              Einmal senden
            </Button>
            <Button size="sm" onClick={() => sharing.setChoice("on")}>
              Immer teilen
            </Button>
          </div>
        </section>
      )}
      {isDriver && sharing.choice !== null && (
        <p
          role="status"
          className="flex items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2 text-xs text-fg-muted"
        >
          <LocateFixed
            className={`h-3.5 w-3.5 shrink-0 ${sharing.enabled ? "text-good-text" : "text-fg-subtle"}`}
            aria-hidden
          />
          <span className="min-w-0 flex-1">
            {sharing.enabled
              ? sharing.error
                ? `Standort nicht übertragen: ${sharing.error}`
                : sharing.last
                  ? `Standort geteilt · zuletzt ${fmt.clock(sharing.last.at)}${
                      sharing.last.accuracy ? ` (± ${Math.round(sharing.last.accuracy)} m)` : ""
                    }`
                  : sharing.busy
                    ? "Standort wird ermittelt …"
                    : "Standort wird geteilt"
              : "Standortfreigabe aus"}
          </span>
          <button
            type="button"
            onClick={() => sharing.setChoice(sharing.enabled ? "off" : "on")}
            className="shrink-0 rounded-lg px-2 py-1 font-medium text-accent-text hover:bg-surface-2"
          >
            {sharing.enabled ? "Beenden" : "Einschalten"}
          </button>
        </p>
      )}
      <DriverMessages query={query} unread={status.data?.unread ?? 0} reload={reload} />
    </>
  );
}

/**
 * Nachrichten der Disposition (Abfrage über ``driver/status``): Hinweis bei ungelesenen
 * Nachrichten (mit Vibration, sofern das Gerät sie unterstützt) und Verlauf im Dialog.
 */
function DriverMessages({
  query,
  unread,
  reload,
}: {
  query: string;
  unread: number;
  reload: () => void;
}) {
  const [open, setOpen] = useState(false);
  const seen = useRef(0);
  useEffect(() => {
    if (unread > seen.current && !open) navigator.vibrate?.([200, 100, 200]);
    seen.current = unread;
  }, [unread, open]);
  const close = useCallback(() => {
    setOpen(false);
    reload();
  }, [reload]);
  return (
    <>
      {unread > 0 ? (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="flex items-center gap-3 rounded-2xl border border-accent bg-accent-soft px-4 py-3 text-left"
        >
          <MessageSquare className="h-5 w-5 shrink-0 text-accent-text" aria-hidden />
          <span className="flex-1 text-sm font-semibold text-fg">
            {unread === 1 ? "Neue Nachricht" : `${unread} neue Nachrichten`} der Disposition
          </span>
          <span className="text-xs text-accent-text">Öffnen</span>
        </button>
      ) : (
        <Button size="sm" className="self-start" onClick={() => setOpen(true)}>
          <MessageSquare className="h-4 w-4" aria-hidden /> Nachrichten an die Disposition
        </Button>
      )}
      <Dialog open={open} onClose={close} title="Nachrichten · Disposition">
        {open && <MessageThread mode="driver" query={query} />}
      </Dialog>
    </>
  );
}

function DriverStart({ initialError }: { initialError?: string | null }) {
  const { loginDemo, redeemCode } = useSession();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState<"code" | "demo" | null>(null);
  const [error, setError] = useState<string | null>(initialError ?? null);
  const digits = code.replace(/\D/g, "").slice(0, 6);

  const pair = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("code");
    setError(null);
    try {
      await redeemCode(digits);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <section className="flex flex-col gap-3 rounded-2xl border border-line bg-surface p-4 shadow-card">
        <h2 className="flex items-center gap-2 text-base font-semibold text-fg">
          <Link2 className="h-4 w-4 text-accent-text" aria-hidden /> Mit der Disposition koppeln
        </h2>
        <p className="text-xs text-fg-muted">
          Die Disposition erzeugt unter <em>Fahrer → Fahrergerät koppeln</em> einen sechsstelligen
          Code (10 Minuten gültig). Alternativ den angezeigten QR-Code mit der Kamera scannen.
        </p>
        <form onSubmit={pair} className="flex gap-2">
          <Input
            aria-label="Kopplungscode"
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="123 456"
            value={digits}
            onChange={(e) => setCode(e.target.value)}
            className="h-12 flex-1 text-center font-mono text-xl tracking-[0.3em]"
          />
          <Button
            type="submit"
            variant="primary"
            className="h-12"
            busy={busy === "code"}
            disabled={digits.length !== 6 || busy !== null}
          >
            Koppeln
          </Button>
        </form>
        {error && (
          <p role="alert" className="text-sm text-bad-text">
            {error}
          </p>
        )}
      </section>

      <section className="flex flex-col gap-2 rounded-2xl border border-line bg-surface p-4">
        <h2 className="text-sm font-semibold text-fg">Weitere Möglichkeiten</h2>
        <Button
          icon={FlaskConical}
          busy={busy === "demo"}
          disabled={busy !== null}
          onClick={async () => {
            setBusy("demo");
            setError(null);
            try {
              await loginDemo("driver");
            } catch (err) {
              setError(err instanceof Error ? err.message : String(err));
            } finally {
              setBusy(null);
            }
          }}
        >
          Demo als Fahrer ausprobieren
        </Button>
        <p className="text-[11px] text-fg-subtle">
          Eigene Demo mit simulierten Daten, ohne Verbindung zu einer Disposition.
        </p>
        <Link
          href="/anmelden"
          className="mt-1 inline-flex items-center justify-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-fg hover:bg-surface-2"
        >
          <LogIn className="h-4 w-4" aria-hidden /> Mit Benutzerkonto anmelden
        </Link>
      </section>
    </div>
  );
}

/** Hinweis im Browser: Android-App für GPS bei gesperrtem Bildschirm und Offline-Betrieb. */
function InstallHint() {
  return (
    <Link
      href="/fahrer-app/installieren"
      className="flex items-center gap-3 rounded-2xl border border-dashed border-line-strong p-3 text-xs text-fg-muted hover:bg-surface-2"
    >
      <Download className="h-5 w-5 shrink-0 text-accent-text" aria-hidden />
      <span>
        <strong className="block text-fg">Android-App installieren</strong>
        Standortübertragung auch bei gesperrtem Bildschirm, Start ohne Browser.
      </span>
    </Link>
  );
}

/** Fahrer-App: Touren des Fahrers, Stoppabwicklung, Tätigkeit, Standort, Meldungen. */
export function DriverApp() {
  const { session, principal, ready, error, retry, can, loginDemo, logout, redeemCode, notice } =
    useSession();
  const native = useNativeApp();
  const [codeError, setCodeError] = useState<string | null>(null);
  const [redeeming, setRedeeming] = useState(false);
  const handled = useRef(false);

  // QR-Link ?code=123456: Code einmalig einlösen, danach aus der Adresse entfernen
  useEffect(() => {
    if (!ready || handled.current) return;
    handled.current = true;
    const code = new URLSearchParams(window.location.search).get("code");
    if (!code) return;
    window.history.replaceState(null, "", window.location.pathname);
    if (!/^\d{6}$/.test(code)) return;
    const run = async () => {
      setRedeeming(true);
      try {
        await redeemCode(code);
      } catch (e) {
        setCodeError(e instanceof Error ? e.message : String(e));
      } finally {
        setRedeeming(false);
      }
    };
    void run();
  }, [ready, redeemCode]);
  const [driverId, setDriverId] = useState("");
  const [tourId, setTourId] = useState<string | null>(null);
  const isDriver = principal?.role === "driver";
  const allowed = can("driver_app");
  const drivers = useResource<{ drivers: DriverRow[] }>(allowed && !isDriver ? "drivers" : null);
  const query = isDriver ? "" : driverId ? `?driver_id=${enc(driverId)}` : "";
  const path = allowed && (isDriver || driverId) ? `driver/tours${query}` : null;
  // Gerätespeicher je Arbeitsbereich und Fahrer (Offline-Puffer, zuletzt geladene Touren)
  const scope =
    principal && (isDriver || driverId)
      ? `${principal.workspace}:${principal.sid ?? principal.user_id ?? ""}:${isDriver ? (principal.driver_id ?? "") : driverId}`
      : null;
  useEffect(() => {
    configureOutbox(scope);
  }, [scope]);
  useEffect(() => {
    // Offline-Start der Web-App (PWA); in der Android-App lädt die Hülle dieselbe Seite
    if (process.env.NODE_ENV !== "production" || !("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => undefined);
  }, []);
  const outbox = useOutbox();
  const res = useCachedResource<{
    meta: Meta;
    driver: { id: string; name: string };
    tours: DriverTour[];
  }>(path, 20_000, scope ? `tms-cache:tours:${scope}` : null);
  const tours = useMemo(
    () => applyPending(res.data?.tours ?? [], outbox.items),
    [res.data, outbox.items],
  );
  const tour = tours.find((t) => t.id === tourId) ?? null;
  const reloadTours = res.reload;
  useEffect(() => {
    // Nach erfolgreicher Übertragung bzw. wieder verfügbarer Verbindung neu laden
    if (outbox.lastSync || outbox.online) reloadTours();
  }, [outbox.lastSync, outbox.online, reloadTours]);

  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-md flex-col gap-4 px-4 py-4">
      <header className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-[11px] text-fg-subtle">Fahrer-App</p>
          <h1 className="truncate text-base font-semibold text-fg">
            {res.data?.driver.name ?? principal?.name ?? (ready ? "Nicht gekoppelt" : "…")}
          </h1>
        </div>
        {res.data?.meta.simulated && <SimulatedBadge />}
        <ThemeToggle />
        {principal && !isDriver && (
          <Link href="/" className="rounded-lg px-2 py-1 text-xs text-accent-text hover:underline">
            Disposition
          </Link>
        )}
        {principal && (
          <button
            type="button"
            onClick={() => logout("/fahrer-app")}
            aria-label="Abmelden"
            className="rounded-lg p-2 text-fg-subtle hover:bg-surface-2"
          >
            <LogOut className="h-4 w-4" aria-hidden />
          </button>
        )}
      </header>

      {isDriver && principal?.workspace === "demo" && session?.via === "demo" && (
        <div className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 px-3 py-2.5 text-xs text-fg-muted">
          <p>
            <strong className="text-fg">Eigene Demo auf diesem Gerät.</strong> Meldungen und
            GPS-Positionen erscheinen nicht in der Disposition an einem anderen Gerät. Für die
            Live-Ortung dort unter <em>Fahrer → Fahrergerät koppeln</em> einen Code erzeugen.
          </p>
          <Button size="sm" className="self-start" onClick={() => logout("/fahrer-app")}>
            Mit Disposition koppeln
          </Button>
        </div>
      )}

      {!ready || redeeming ? (
        <p className="flex items-center gap-2 text-sm text-fg-subtle">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden />{" "}
          {redeeming ? "Gerät wird gekoppelt …" : "Sitzung wird geöffnet …"}
        </p>
      ) : error && !principal ? (
        <ErrorState message={error} onRetry={retry} />
      ) : !principal ? (
        <DriverStart key={codeError ?? notice ?? ""} initialError={codeError ?? notice} />
      ) : !allowed ? (
        <EmptyState
          title="Kein Zugriff auf die Fahrer-App"
          hint="Diese Rolle darf die Fahrer-App nicht nutzen."
        />
      ) : (
        <>
          {!isDriver && (
            <section className="flex flex-col gap-2 rounded-2xl border border-dashed border-line-strong p-3">
              <p className="text-xs text-fg-muted">
                Vorschau als Disposition: Fahrer wählen. Aktionen werden im Namen der Disposition
                protokolliert.
              </p>
              <Select
                aria-label="Fahrer"
                value={driverId}
                placeholder="Fahrer wählen …"
                onChange={(e) => {
                  setDriverId(e.target.value);
                  setTourId(null);
                }}
                options={(drivers.data?.drivers ?? [])
                  .filter((d) => d.active)
                  .map((d) => ({
                    value: d.id,
                    label: `${d.name}${d.tour_number ? ` · ${d.tour_number}` : ""}`,
                  }))}
              />
              {principal.workspace === "demo" && driverId && (
                <Button size="sm" onClick={() => void loginDemo("driver", driverId)}>
                  Als dieser Fahrer anmelden (Demo)
                </Button>
              )}
            </section>
          )}
          {path && <DriverPresence query={query} scope={scope} isDriver={isDriver} />}
          {!path ? null : res.error && !res.data ? (
            <ErrorState message={res.error} onRetry={res.reload} />
          ) : !res.data ? (
            <div className="flex flex-col gap-2">
              <Skeleton className="h-24" />
              <Skeleton className="h-24" />
            </div>
          ) : tour ? (
            <>
              {res.stale && <SyncBanner stale updatedAt={res.updatedAt} />}
              <TourView
                tour={tour}
                query={query}
                meta={res.data.meta}
                scope={scope ?? ""}
                onBack={() => setTourId(null)}
                reload={res.reload}
              />
            </>
          ) : (
            <>
              <SyncBanner stale={res.stale} updatedAt={res.updatedAt} />
              {tours.length === 0 ? (
                <EmptyState
                  title="Keine Touren"
                  hint="Freigegebene Touren von heute und den nächsten zwei Tagen erscheinen hier."
                />
              ) : (
                <ul className="flex flex-col gap-2">
                  {tours.map((t) => (
                    <li key={t.id}>
                      <button
                        type="button"
                        onClick={() => setTourId(t.id)}
                        className="flex w-full flex-col gap-1 rounded-2xl border border-line bg-surface p-4 text-left shadow-card hover:bg-surface-2"
                      >
                        <span className="flex items-center gap-2">
                          <span className="text-sm font-semibold text-fg">{t.number}</span>
                          <Pill
                            tone={
                              t.status === "completed"
                                ? "good"
                                : t.status === "aborted"
                                  ? "bad"
                                  : t.phase === "in_progress"
                                    ? "accent"
                                    : "idle"
                            }
                          >
                            {statusLabel(
                              "tour",
                              t.phase === "in_progress" ? "in_progress" : t.status,
                            )}
                          </Pill>
                        </span>
                        <span className="text-xs text-fg-muted tabular-nums">
                          {fmt.dateTime(t.planned_start)}–{fmt.clock(t.planned_end)} ·{" "}
                          {t.stops.filter((s) => s.kind === "delivery").length} Stopps ·{" "}
                          {t.vehicle?.plate}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <DutyPanel query={query} cacheKey={scope ? `tms-cache:duty:${scope}` : null} />
            </>
          )}
          {!native && <InstallHint />}
        </>
      )}
      <p className="mt-auto pt-6 text-center text-[10px] text-fg-subtle">
        Standortdaten dienen ausschließlich der Disposition laufender Touren und sind kein Nachweis
        von Lenk- und Ruhezeiten.
      </p>
    </div>
  );
}
