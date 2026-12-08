"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "./api";

/**
 * Standortfreigabe der Fahrer-App (Gerätestandort, auch ohne laufende Tour).
 *
 * Der Fahrer entscheidet ausdrücklich (Einwilligung direkt nach der Kopplung, jederzeit
 * widerrufbar); die Wahl liegt je Gerät und Fahrer im Gerätespeicher. Bei erteilter Freigabe
 * sendet die App bei geöffneter App alle 30 s den Standort, sofort beim Öffnen bzw. Entsperren
 * und auf Anfrage der Disposition. Läuft gerade die Standortübertragung einer Tour
 * (Tourbildschirm), sendet diese; die Freigabe pausiert dann, damit nichts doppelt ankommt.
 */

export type ShareChoice = "on" | "off" | null;

const PREFIX = "tms:share-location:";
export const SHARE_INTERVAL_MS = 30_000;

export function readShare(scope: string | null): ShareChoice {
  if (!scope) return null;
  try {
    const v = localStorage.getItem(PREFIX + scope);
    return v === "on" || v === "off" ? v : null;
  } catch {
    return null;
  }
}

function writeShare(scope: string, value: Exclude<ShareChoice, null>) {
  try {
    localStorage.setItem(PREFIX + scope, value);
  } catch {
    /* Speicher nicht verfügbar: Wahl gilt bis zum Neustart der App */
  }
}

let tourTracking = 0;

/** Tourbildschirm meldet laufende Standortübertragung (verhindert doppelte Sendungen). */
export function setTourTracking(active: boolean) {
  tourTracking = Math.max(0, tourTracking + (active ? 1 : -1));
}

export interface SharedFix {
  at: string;
  accuracy: number | null;
}

const GEO_ERRORS: Record<number, string> = {
  1: "Standortfreigabe im Browser bzw. in den Handy-Einstellungen verweigert",
  2: "Position nicht ermittelbar",
  3: "Zeitüberschreitung bei der Ortung",
};

export function useLocationSharing(scope: string | null, active: boolean) {
  const [stored, setStored] = useState<{ scope: string | null; choice: ShareChoice }>(() => ({
    scope,
    choice: readShare(scope),
  }));
  const choice = stored.scope === scope ? stored.choice : readShare(scope);
  const [last, setLast] = useState<SharedFix | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);

  const setChoice = useCallback(
    (value: Exclude<ShareChoice, null>) => {
      if (!scope) return;
      writeShare(scope, value);
      setStored({ scope, choice: value });
    },
    [scope],
  );

  /** Einmalig orten und senden; ``force`` sendet auch während der Tourübertragung. */
  const sendNow = useCallback((force = false) => {
    if (inFlight.current || (!force && tourTracking > 0)) return;
    if (typeof navigator === "undefined" || !("geolocation" in navigator)) {
      setError("Dieses Gerät bietet keine Ortung an.");
      return;
    }
    inFlight.current = true;
    setBusy(true);
    navigator.geolocation.getCurrentPosition(
      (p) => {
        const at = new Date().toISOString();
        api("POST", "driver/location", {
          lat: Number(p.coords.latitude.toFixed(5)),
          lng: Number(p.coords.longitude.toFixed(5)),
          accuracy_m: Number.isFinite(p.coords.accuracy) ? Math.round(p.coords.accuracy) : null,
          at,
        })
          .then(() => {
            setLast({ at, accuracy: p.coords.accuracy ?? null });
            setError(null);
          })
          .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
          .finally(() => {
            inFlight.current = false;
            setBusy(false);
          });
      },
      (err) => {
        inFlight.current = false;
        setBusy(false);
        setError(GEO_ERRORS[err.code] ?? err.message);
      },
      { enableHighAccuracy: true, maximumAge: 10_000, timeout: 20_000 },
    );
  }, []);

  const enabled = active && choice === "on";
  useEffect(() => {
    if (!enabled) return;
    const first = window.setTimeout(() => sendNow(), 0); // sofort nach Freigabe bzw. Start
    const timer = window.setInterval(() => sendNow(), SHARE_INTERVAL_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") sendNow();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [enabled, sendNow]);

  return { choice, setChoice, enabled, sendNow, last, error, busy };
}
