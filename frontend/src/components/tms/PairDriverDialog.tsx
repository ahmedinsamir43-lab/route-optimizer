"use client";

import { Copy, Download, Link2, RefreshCw, Smartphone } from "lucide-react";
import QRCode from "qrcode";
import { useCallback, useEffect, useState } from "react";

import { Button, Field, Select } from "@/components/ui/Form";
import { QrSvg } from "@/components/tms/InstallApp";
import { Dialog } from "@/components/ui/Overlay";
import { api } from "@/lib/tms/api";
import { useResource, useToast } from "@/lib/tms/hooks";
import { useSession } from "@/lib/tms/session";
import type { DriverRow } from "@/lib/tms/types";

interface Pairing {
  code: string;
  expires_at: string;
  ttl_seconds: number;
  driver: { id: string; name: string };
  path: string;
}

/**
 * Fahrergerät koppeln: erzeugt einen einmaligen Kopplungscode (10 min) samt QR-Code.
 * Das Gerät arbeitet danach im selben Arbeitsbereich wie die Disposition (Demo: dieselbe Sandbox).
 */
export function PairDriverDialog({
  open,
  onClose,
  driverId,
}: {
  open: boolean;
  onClose: () => void;
  driverId?: string;
}) {
  const { principal } = useSession();
  const toast = useToast();
  const drivers = useResource<{ drivers: DriverRow[] }>(open ? "drivers" : null);
  const [selected, setSelected] = useState(driverId ?? "");
  const [pairing, setPairing] = useState<Pairing | null>(null);
  const [svg, setSvg] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [step, setStep] = useState<"install" | "pair">("pair");
  const installUrl =
    typeof window === "undefined" ? "" : `${window.location.origin}/fahrer-app/installieren`;

  const url = pairing ? `${window.location.origin}${pairing.path}` : "";
  const remaining = pairing
    ? Math.max(0, Math.round((new Date(pairing.expires_at).getTime() - now) / 1000))
    : 0;

  const create = useCallback(async (id: string) => {
    if (!id) return;
    setBusy(true);
    setError(null);
    try {
      const p = await api<Pairing>("POST", "auth/pair", { driver_id: id });
      setPairing(p);
      setNow(Date.now());
      setSvg(
        await QRCode.toString(`${window.location.origin}${p.path}`, {
          type: "svg",
          margin: 1,
          errorCorrectionLevel: "M",
          color: { dark: "#0b1020", light: "#ffffff" },
        }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setPairing(null);
    } finally {
      setBusy(false);
    }
  }, []);

  // Countdown
  useEffect(() => {
    if (!pairing) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [pairing]);

  const close = () => {
    setStep("pair");
    setPairing(null);
    setSvg("");
    setError(null);
    onClose();
  };

  const options = (drivers.data?.drivers ?? [])
    .filter((d) => d.active)
    .map((d) => ({ value: d.id, label: `${d.name}${d.tour_number ? ` · ${d.tour_number}` : ""}` }));

  return (
    <Dialog
      open={open}
      onClose={close}
      title="Fahrergerät koppeln"
      footer={
        <>
          <Button onClick={close}>Schließen</Button>
          {step === "install" ? (
            <Button variant="primary" icon={Link2} onClick={() => setStep("pair")}>
              Weiter zur Kopplung
            </Button>
          ) : (
            <Button
              variant="primary"
              icon={pairing ? RefreshCw : Smartphone}
              busy={busy}
              disabled={!selected}
              onClick={() => void create(selected)}
            >
              {pairing ? "Neuen Code erzeugen" : "Code erzeugen"}
            </Button>
          )}
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <div className="grid grid-cols-2 gap-1 rounded-xl bg-surface-2/70 p-1" role="tablist">
          {(
            [
              ["install", "1 · App installieren", Download],
              ["pair", "2 · Gerät koppeln", Link2],
            ] as const
          ).map(([v, label, Icon]) => (
            <button
              key={v}
              type="button"
              role="tab"
              aria-selected={step === v}
              onClick={() => setStep(v)}
              className={`inline-flex h-9 items-center justify-center gap-1.5 rounded-lg text-xs font-medium ${step === v ? "bg-surface text-fg shadow-card" : "text-fg-muted"}`}
            >
              <Icon className="h-3.5 w-3.5" aria-hidden /> {label}
            </button>
          ))}
        </div>

        {step === "install" ? (
          <div className="flex flex-col items-center gap-3 sm:flex-row sm:items-start">
            {installUrl && <QrSvg value={installUrl} label="QR-Code zum Download der Fahrer-App" />}
            <div className="flex min-w-0 flex-col gap-2 text-sm text-fg-muted">
              <p>
                Fahrer scannt den QR-Code mit der Handykamera und lädt die Android-App (APK)
                herunter. Die Seite erklärt die Installation Schritt für Schritt.
              </p>
              <p className="text-xs text-fg-subtle">
                Danach in der App den Kopplungscode aus Schritt 2 eingeben. Ohne Android-Gerät
                funktioniert die Fahrer-App auch im Browser.
              </p>
              <Button
                size="sm"
                icon={Copy}
                className="self-start"
                onClick={() => {
                  void navigator.clipboard?.writeText(installUrl).then(
                    () => toast("good", "Download-Link kopiert"),
                    () => toast("bad", "Kopieren nicht möglich"),
                  );
                }}
              >
                Download-Link kopieren
              </Button>
            </div>
          </div>
        ) : (
          <>
            <Field label="Fahrer">
              {(id) => (
                <Select
                  id={id}
                  value={selected}
                  placeholder={drivers.loading ? "Fahrer werden geladen …" : "Fahrer wählen …"}
                  onChange={(e) => {
                    setSelected(e.target.value);
                    setPairing(null);
                    setSvg("");
                  }}
                  options={options}
                />
              )}
            </Field>

            {error && (
              <p role="alert" className="text-sm text-bad-text">
                {error}
              </p>
            )}

            {pairing && remaining > 0 ? (
              <div className="flex flex-col items-center gap-3 sm:flex-row sm:items-start">
                <div
                  className="h-44 w-44 shrink-0 overflow-hidden rounded-xl bg-white p-1"
                  role="img"
                  aria-label={`QR-Code für ${pairing.driver.name}`}
                  dangerouslySetInnerHTML={{ __html: svg }}
                />
                <div className="flex min-w-0 flex-col gap-2 text-sm">
                  <p className="text-fg-muted">Kopplungscode für {pairing.driver.name}</p>
                  <p className="font-mono text-3xl font-semibold tracking-[0.25em] text-fg tabular-nums">
                    {pairing.code.slice(0, 3)} {pairing.code.slice(3)}
                  </p>
                  <p className="text-xs text-fg-subtle tabular-nums">
                    gültig noch {Math.floor(remaining / 60)}:
                    {String(remaining % 60).padStart(2, "0")} min · nur einmal verwendbar
                  </p>
                  <Button
                    size="sm"
                    icon={Copy}
                    className="self-start"
                    onClick={() => {
                      void navigator.clipboard?.writeText(url).then(
                        () => toast("good", "Link kopiert"),
                        () => toast("bad", "Kopieren nicht möglich"),
                      );
                    }}
                  >
                    Link kopieren
                  </Button>
                </div>
              </div>
            ) : pairing ? (
              <p className="text-sm text-warn-text">
                Der Code ist abgelaufen. Bitte neuen Code erzeugen.
              </p>
            ) : null}

            <ol className="list-decimal space-y-1 pl-5 text-xs text-fg-muted">
              <li>
                <strong className="text-fg">Android-App:</strong> Code unter „Mit der Disposition
                koppeln“ eingeben.
              </li>
              <li>
                <strong className="text-fg">Ohne App:</strong> QR-Code mit der Handykamera scannen;
                die Fahrer-App öffnet sich im Browser.
              </li>
            </ol>
            <p className="text-xs text-fg-subtle">
              {principal?.workspace === "demo"
                ? "Das Fahrergerät arbeitet in Ihrer Demo-Sandbox: Rückmeldungen und Positionen erscheinen sofort in Disposition, Live-Karte und Control Tower."
                : "Hat der Fahrer noch kein Benutzerkonto, wird ein Gerätekonto ohne Passwort angelegt (Anmeldung nur per Kopplungscode). Die Kopplung wird protokolliert."}
            </p>
          </>
        )}
      </div>
    </Dialog>
  );
}
