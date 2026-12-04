"use client";

import { FlaskConical, LogIn, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { Button, Field, Input } from "@/components/ui/Form";
import { api } from "@/lib/tms/api";
import { ROLE_OPTIONS, useSession, type Role } from "@/lib/tms/session";

interface AuthConfig {
  demo: boolean;
  live: "ready" | "needs_admin" | "unavailable";
}

/** Anmeldung: Demo (ohne Passwort, eigene Sandbox) oder Betrieb (E-Mail und Passwort). */
export function LoginPage() {
  const router = useRouter();
  const { principal, loginDemo, loginLive } = useSession();
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [role, setRole] = useState<Role>("dispatcher");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<"demo" | "live" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<AuthConfig>("GET", "auth/config")
      .then(setConfig)
      .catch(() => setConfig({ demo: true, live: "unavailable" }));
  }, []);

  const go = (r: string) => router.push(r === "driver" ? "/fahrer-app" : "/");

  const demo = async () => {
    setBusy("demo");
    setError(null);
    try {
      await loginDemo(role);
      go(role);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };
  const live = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("live");
    setError(null);
    try {
      const p = await loginLive(email.trim(), password);
      setPassword("");
      go(p.role);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-6 px-4 py-10">
      <div className="absolute top-4 right-4">
        <ThemeToggle />
      </div>
      <div className="text-center">
        <h1 className="text-xl font-semibold tracking-tight text-fg">Transport Management</h1>
        <p className="mt-1 text-sm text-fg-subtle">
          Disposition, Tourenplanung, Control Tower und Fahrer-App
        </p>
        {principal && (
          <p className="mt-2 text-xs text-fg-muted">
            Aktuell angemeldet: {principal.name} ({principal.role_label},{" "}
            {principal.workspace === "demo" ? "Demo" : "Betrieb"})
          </p>
        )}
      </div>
      <div className="grid w-full max-w-4xl gap-4 md:grid-cols-2">
        <section className="flex flex-col gap-4 rounded-2xl border border-line bg-surface p-5 shadow-card">
          <header className="flex items-center gap-2">
            <FlaskConical className="h-5 w-5 text-violet-text" aria-hidden />
            <h2 className="text-base font-semibold text-fg">Demo ausprobieren</h2>
          </header>
          <p className="text-xs text-fg-muted">
            Ohne Anmeldung. Sie erhalten eine eigene Sandbox mit simulierten Daten (2 Depots, 10
            Fahrer, 12 Fahrzeuge). Änderungen bleiben in Ihrer Sitzung und werden nicht dauerhaft
            gespeichert.
          </p>
          <fieldset className="flex flex-col gap-1.5">
            <legend className="mb-1 text-xs font-medium text-fg-muted">Rolle</legend>
            {ROLE_OPTIONS.map((r) => (
              <label
                key={r.value}
                className={`flex cursor-pointer items-start gap-2.5 rounded-xl border px-3 py-2 ${
                  role === r.value
                    ? "border-accent bg-accent-soft/40"
                    : "border-line hover:bg-surface-2"
                }`}
              >
                <input
                  type="radio"
                  name="role"
                  value={r.value}
                  checked={role === r.value}
                  onChange={() => setRole(r.value)}
                  className="mt-1"
                />
                <span>
                  <span className="block text-sm text-fg">{r.label}</span>
                  <span className="block text-[11px] text-fg-subtle">{r.hint}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <Button variant="primary" busy={busy === "demo"} onClick={demo}>
            Demo starten
          </Button>
        </section>

        <section className="flex flex-col gap-4 rounded-2xl border border-line bg-surface p-5 shadow-card">
          <header className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-good-text" aria-hidden />
            <h2 className="text-base font-semibold text-fg">Betrieb</h2>
          </header>
          <p className="text-xs text-fg-muted">
            Anmeldung mit Benutzerkonto. Betriebsdaten werden gespeichert und sind von der Demo
            getrennt. Konten legt ein Administrator unter Einstellungen → Benutzer an.
          </p>
          {config?.live === "needs_admin" && (
            <p className="rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-xs text-warn-text">
              Noch kein Benutzer vorhanden. Der erste Administrator wird beim Start des Servers aus
              den Umgebungsvariablen TMS_ADMIN_EMAIL und TMS_ADMIN_PASSWORD angelegt.
            </p>
          )}
          {config?.live === "unavailable" && (
            <p className="rounded-lg border border-bad/40 bg-bad-soft px-3 py-2 text-xs text-bad-text">
              Der Betriebsdatenspeicher ist derzeit nicht erreichbar. Die Demo bleibt nutzbar.
            </p>
          )}
          <form onSubmit={live} className="flex flex-col gap-3">
            <Field label="E-Mail">
              {(id) => (
                <Input
                  id={id}
                  type="email"
                  autoComplete="username"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              )}
            </Field>
            <Field label="Passwort">
              {(id) => (
                <Input
                  id={id}
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              )}
            </Field>
            <Button
              type="submit"
              variant="primary"
              icon={LogIn}
              busy={busy === "live"}
              disabled={!email || !password || config?.live === "unavailable"}
            >
              Anmelden
            </Button>
          </form>
        </section>
      </div>
      {error && (
        <p role="alert" className="max-w-md text-center text-sm text-bad-text">
          {error}
        </p>
      )}
      <p className="max-w-xl text-center text-[11px] text-fg-subtle">
        Lenkzeitangaben sind Schätzungen und kein rechtsverbindlicher Nachweis. Eine vollständige
        rechtliche Prüfung (u. a. DSGVO, BetrVG) ist vor dem Produktiveinsatz erforderlich.
      </p>
    </main>
  );
}
