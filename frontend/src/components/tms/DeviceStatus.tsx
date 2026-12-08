"use client";

import { Satellite, Smartphone } from "lucide-react";

import { Pill } from "@/components/ui/Pill";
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
