"use client";

import { ArrowLeft, Download, ShieldCheck, Smartphone } from "lucide-react";
import Link from "next/link";
import QRCode from "qrcode";
import { useEffect, useState } from "react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { isAndroid } from "@/lib/tms/navigation";

interface AppInfo {
  android: { url: string | null; package: string; min_android: string; signed_for_store: boolean };
}

/** QR-Code als SVG (dunkel auf weiß, unabhängig vom Farbschema gut lesbar). */
export function QrSvg({
  value,
  label,
  size = "h-44 w-44",
}: {
  value: string;
  label: string;
  size?: string;
}) {
  const [svg, setSvg] = useState("");
  useEffect(() => {
    let cancelled = false;
    QRCode.toString(value, {
      type: "svg",
      margin: 1,
      errorCorrectionLevel: "M",
      color: { dark: "#0b1020", light: "#ffffff" },
    }).then(
      (s) => {
        if (!cancelled) setSvg(s);
      },
      () => undefined,
    );
    return () => {
      cancelled = true;
    };
  }, [value]);
  return (
    <div
      className={`${size} shrink-0 overflow-hidden rounded-xl bg-white p-1`}
      role="img"
      aria-label={label}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}

export function useAppInfo() {
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    fetch("/api/tms/app/info", { cache: "no-store" })
      .then((r) =>
        r.ok ? (r.json() as Promise<AppInfo>) : Promise.reject(new Error(`Fehler ${r.status}`)),
      )
      .then(
        (d) => {
          if (!cancelled) setInfo(d);
        },
        (e: unknown) => {
          if (!cancelled) setError(e instanceof Error ? e.message : String(e));
        },
      );
    return () => {
      cancelled = true;
    };
  }, []);
  return { info, error };
}

/**
 * Installationsseite der Android-Fahrer-App (öffentlich, für Fahrer und Interessierte).
 * Am Rechner: QR-Code mit dem Handy scannen. Am Android-Gerät: APK direkt laden.
 */
export function InstallApp() {
  const { info, error } = useAppInfo();
  const [android, setAndroid] = useState(false);
  const [origin, setOrigin] = useState("");
  useEffect(() => {
    // erst im Browser bekannt (keine Abweichung beim Vorab-Rendern)
    const id = window.setTimeout(() => {
      setAndroid(isAndroid());
      setOrigin(window.location.origin);
    }, 0);
    return () => window.clearTimeout(id);
  }, []);
  const apk = info?.android.url ?? null;
  const page = origin ? `${origin}/fahrer-app/installieren` : "";

  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-md flex-col gap-4 px-4 py-4">
      <header className="flex items-center gap-2">
        <Link
          href="/fahrer-app"
          className="inline-flex items-center gap-1 text-xs text-fg-muted hover:text-fg"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden /> Fahrer-App
        </Link>
        <span className="flex-1" />
        <ThemeToggle />
      </header>

      <section className="flex flex-col gap-3 rounded-2xl border border-line bg-surface p-4 shadow-card">
        <h1 className="flex items-center gap-2 text-lg font-semibold text-fg">
          <Smartphone className="h-5 w-5 text-accent-text" aria-hidden /> Fahrer-App für Android
        </h1>
        <p className="text-sm text-fg-muted">
          Stopps, Karte und Navigation, Rückmeldungen auch im Funkloch, Standortübertragung bei
          gesperrtem Bildschirm sowie Lenk- und Ruhezeiten.
        </p>

        {error && <p className="text-sm text-bad-text">Download-Link nicht verfügbar: {error}</p>}

        {apk && (
          <>
            {android ? (
              <a
                href={apk}
                className="inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-accent px-4 text-base font-semibold text-white shadow-card hover:bg-accent/90"
              >
                <Download className="h-5 w-5" aria-hidden /> App herunterladen (APK)
              </a>
            ) : (
              <div className="flex flex-col items-center gap-2 sm:flex-row sm:items-start">
                {page && <QrSvg value={page} label="QR-Code zur Installationsseite" />}
                <p className="text-sm text-fg-muted">
                  QR-Code mit der Kamera des Android-Handys scannen. Auf dem Handy öffnet sich diese
                  Seite mit dem Download.{" "}
                  <a href={apk} className="text-accent-text underline-offset-2 hover:underline">
                    APK direkt laden
                  </a>
                </p>
              </div>
            )}
          </>
        )}
      </section>

      <section className="flex flex-col gap-2 rounded-2xl border border-line bg-surface p-4">
        <h2 className="text-sm font-semibold text-fg">Installation in drei Schritten</h2>
        <ol className="list-decimal space-y-2 pl-5 text-sm text-fg-muted">
          <li>
            Datei <code className="text-fg">tms-fahrer.apk</code> laden und öffnen. Android fragt
            einmalig, ob der Browser Apps installieren darf: <em>Zulassen</em> wählen.
          </li>
          <li>
            App „TMS Fahrer“ öffnen. Standort <em>„Immer zulassen“</em> und Benachrichtigungen
            erlauben, sonst wird bei gesperrtem Bildschirm keine Position übertragen.
          </li>
          <li>
            In der Disposition unter <em>Fahrer → Fahrergerät koppeln</em> einen Code erzeugen und
            in der App eingeben (oder „Demo als Fahrer ausprobieren“).
          </li>
        </ol>
        <p className="text-xs text-fg-subtle">
          Bei manchen Herstellern (z. B. Samsung, Xiaomi, Huawei) zusätzlich in den
          Akku-Einstellungen für „TMS Fahrer“ <em>„Nicht optimieren“</em> bzw. „Keine
          Einschränkungen“ wählen, damit Android die Standortübertragung nicht beendet.
        </p>
      </section>

      <section className="flex flex-col gap-2 rounded-2xl border border-line bg-surface p-4 text-xs text-fg-muted">
        <p className="flex items-center gap-1.5 font-medium text-fg">
          <ShieldCheck className="h-4 w-4" aria-hidden /> Hinweise
        </p>
        <p>
          Die App wird außerhalb des Play Store verteilt (Paket {info?.android.package ?? "–"}, ab
          Android {info?.android.min_android ?? "7.0"}). Sie lädt die Oberfläche von diesem Server;
          Funktionen werden daher mit jeder neuen Serverversion aktualisiert, ohne neue
          Installation.
        </p>
        <p>
          iPhone oder ohne Installation: Fahrer-App im Browser öffnen und über „Zum Home-Bildschirm“
          hinzufügen. Standortübertragung erfolgt dann nur bei geöffneter App.
        </p>
      </section>
    </div>
  );
}
