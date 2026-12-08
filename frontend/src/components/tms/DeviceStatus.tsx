"use client";

import { LocateFixed, Satellite, Smartphone } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/Form";
import { Pill } from "@/components/ui/Pill";
import { api, enc } from "@/lib/tms/api";
import { fmt } from "@/lib/tms/format";
import type { DeviceBindingInfo, DeviceInfo } from "@/lib/tms/types";

/** Zeitabstand in Sekunden → „gerade eben“, „vor 3 min“ … */
export function agoSeconds(s: number): string {
  if (s < 20) return "gerade eben";
  if (s < 60) return `vor ${s} s`;
  if (s < 3600) return `vor ${Math.round(s / 60)} min`;
  if (s < 86_400) return `vor ${Math.round(s / 3600)} h`;
  return `vor ${Math.round(s / 86_400)} d`;
}

const CLIENT: Record<DeviceInfo["client"], string> = {
  android: "Android-App",
  browser: "Browser",
  unknown: "Fahrer-App",
};

/** Kurzanzeige: Fahrergerät verbunden / zuletzt aktiv / kein Gerät, dazu GPS-Symbol. */
export function DeviceBadge({
  device,
  binding,
}: {
  device: DeviceInfo | null | undefined;
  binding?: DeviceBindingInfo | null;
}) {
  if (!device && binding) {
    return (
      <Pill
        tone="idle"
        title={`${CLIENT[binding.client]} gekoppelt, seit dem Serverstart nicht gemeldet`}
      >
        Gekoppelt · getrennt
      </Pill>
    );
  }
  if (!device) {
    return (
      <Pill tone="idle" title="Kein Fahrergerät gekoppelt oder seit dem Serverstart nicht gemeldet">
        Kein Gerät
      </Pill>
    );
  }
  const tone = device.state === "online" ? "good" : device.state === "idle" ? "warn" : "idle";
  const label =
    device.state === "online"
      ? "Verbunden"
      : device.state === "idle"
        ? agoSeconds(device.seen_seconds_ago)
        : "Getrennt";
  return (
    <span className="inline-flex items-center gap-1">
      <Pill
        tone={tone}
        title={`${CLIENT[device.client]} · zuletzt aktiv ${agoSeconds(device.seen_seconds_ago)}`}
      >
        {label}
      </Pill>
      {device.gps_active && (
        <Satellite
          className="h-3.5 w-3.5 text-good-text"
          aria-label={`GPS ${agoSeconds(device.gps_seconds_ago ?? 0)}`}
        />
      )}
    </span>
  );
}

/** Ausführliche Angaben (Fahrerdetails, Live-Karte). */
export function DeviceDetails({
  device,
  binding,
}: {
  device: DeviceInfo | null | undefined;
  binding?: DeviceBindingInfo | null;
}) {
  if (!device && !binding) {
    return (
      <p className="flex items-center gap-1.5 text-xs text-fg-muted">
        <Smartphone className="h-3.5 w-3.5" aria-hidden /> Kein Fahrergerät verbunden. Koppeln über
        „Fahrergerät koppeln“.
      </p>
    );
  }
  if (!device && binding) {
    return (
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
        <dt className="text-fg-subtle">Fahrergerät</dt>
        <dd className="text-fg">{CLIENT[binding.client]} · seit dem Serverstart nicht gemeldet</dd>
        <dt className="text-fg-subtle">Gekoppelt</dt>
        <dd className="text-fg">{fmt.dateTime(binding.paired_at)}</dd>
      </dl>
    );
  }
  if (!device) return null;
  const rows: [string, string][] = [
    [
      "Fahrergerät",
      `${CLIENT[device.client]} · ${
        device.state === "online"
          ? "verbunden"
          : device.state === "idle"
            ? "zuletzt aktiv " + agoSeconds(device.seen_seconds_ago)
            : "getrennt (" + agoSeconds(device.seen_seconds_ago) + ")"
      }`,
    ],
    [
      "GPS",
      device.gps_seconds_ago === null
        ? "noch keine Position"
        : `${device.gps_source === "simulator" ? "Simulator" : "Gerät"} · ${agoSeconds(device.gps_seconds_ago)}${device.gps_active ? "" : " (veraltet)"}`,
    ],
  ];
  if (device.position)
    rows.push([
      "Standort",
      `${device.position.lat.toFixed(4)}, ${device.position.lng.toFixed(4)}${
        device.position.accuracy_m ? ` (± ${Math.round(device.position.accuracy_m)} m)` : ""
      }`,
    ]);
  if (device.paired_seconds_ago !== null)
    rows.push(["Gekoppelt", agoSeconds(device.paired_seconds_ago)]);
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-fg-subtle">{k}</dt>
          <dd className="text-fg">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * Aktuellen Standort beim gekoppelten Gerät anfragen. Die Fahrer-App fragt alle 10 s nach
 * offenen Anfragen und antwortet bei erteilter Standortfreigabe sofort; bis zur Antwort
 * (höchstens 60 s) werden die Übersichtsdaten alle 3 s neu geladen.
 */
export function LocationRequestButton({
  driverId,
  device,
  onRefresh,
  className = "",
}: {
  driverId: string;
  device: DeviceInfo | null | undefined;
  onRefresh: () => void;
  className?: string;
}) {
  const [request, setRequest] = useState<{ driverId: string; at: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [timedOut, setTimedOut] = useState(false);
  const pending = request?.driverId === driverId ? request : null;
  const positionAt = device?.position?.at ? Date.parse(device.position.at) : 0;
  const received = pending !== null && positionAt >= pending.at - 2_000;

  useEffect(() => {
    if (!pending || received) return;
    const poll = window.setInterval(onRefresh, 3_000);
    const stop = window.setTimeout(() => {
      window.clearInterval(poll);
      setTimedOut(true);
    }, 60_000);
    return () => {
      window.clearInterval(poll);
      window.clearTimeout(stop);
    };
  }, [pending, received, onRefresh]);

  const ask = async () => {
    setError(null);
    setTimedOut(false);
    try {
      const r = await api<{ requested_at: string }>(
        "POST",
        `drivers/${enc(driverId)}/location/request`,
        {},
      );
      setRequest({ driverId, at: Date.parse(r.requested_at) });
      onRefresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className={`flex flex-col gap-1 ${className}`}>
      <Button
        size="sm"
        onClick={() => void ask()}
        disabled={pending !== null && !received && !timedOut}
      >
        <LocateFixed className="h-4 w-4" aria-hidden /> Standort anfragen
      </Button>
      <p role="status" className="text-[11px] text-fg-subtle">
        {error
          ? error
          : !pending
            ? null
            : received
              ? `Standort empfangen (${fmt.clock(device?.position?.at ?? null)}).`
              : timedOut
                ? "Keine Antwort – Fahrer-App vermutlich geschlossen oder Standortfreigabe aus."
                : "Angefragt – Antwort in etwa 10 s, sofern die Fahrer-App geöffnet ist …"}
      </p>
    </div>
  );
}
