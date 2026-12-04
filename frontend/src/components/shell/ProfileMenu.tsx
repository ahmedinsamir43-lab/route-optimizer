"use client";

import { ChevronDown, KeyRound, LogIn, LogOut, Smartphone, UserCog } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Button, Field, Input } from "@/components/ui/Form";
import { Dialog, Popover } from "@/components/ui/Overlay";
import { t } from "@/i18n";
import { api } from "@/lib/tms/api";
import { useAction } from "@/lib/tms/hooks";
import { ROLE_OPTIONS, useSession, type Role } from "@/lib/tms/session";

function initials(name: string) {
  return (
    name
      .replace(/\(.*?\)|Demo –/g, "")
      .trim()
      .split(/\s+/)
      .map((p) => p[0])
      .join("")
      .slice(0, 2)
      .toUpperCase() || "?"
  );
}

function PasswordDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const { busy, run } = useAction();
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Passwort ändern"
      footer={
        <>
          <Button onClick={onClose}>Abbrechen</Button>
          <Button
            variant="primary"
            busy={busy === "pw"}
            disabled={next.length < 10 || !current}
            onClick={async () => {
              const ok = await run(
                "pw",
                () => api("POST", "auth/password", { current, new: next }),
                "Passwort geändert",
              );
              if (ok) {
                setCurrent("");
                setNext("");
                onClose();
              }
            }}
          >
            Speichern
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="Aktuelles Passwort" required>
          {(id) => (
            <Input
              id={id}
              type="password"
              autoComplete="current-password"
              value={current}
              onChange={(e) => setCurrent(e.target.value)}
            />
          )}
        </Field>
        <Field label="Neues Passwort" hint="Mindestens 10 Zeichen" required>
          {(id) => (
            <Input
              id={id}
              type="password"
              autoComplete="new-password"
              value={next}
              onChange={(e) => setNext(e.target.value)}
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}

/** Benutzerprofil: Sitzung, Rollenwechsel (Demo), Passwort (Betrieb), Abmelden. */
export function ProfileMenu() {
  const { principal, loginDemo, logout } = useSession();
  const { busy, run } = useAction();
  const [open, setOpen] = useState(false);
  const [pwOpen, setPwOpen] = useState(false);
  if (!principal) return null;
  const demo = principal.workspace === "demo";

  const switchRole = (role: Role) =>
    run(`role-${role}`, () => loginDemo(role), "Rolle gewechselt").then(() => setOpen(false));

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={t("top.profile")}
        aria-expanded={open}
        className="flex h-9 items-center gap-2 rounded-xl border border-line pr-2 pl-1 text-fg-muted transition hover:bg-surface-2 hover:text-fg"
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-violet to-accent text-[11px] font-semibold text-white">
          {initials(principal.name)}
        </span>
        <span className="hidden text-left leading-tight 2xl:block">
          <span className="block max-w-36 truncate text-xs font-medium text-fg">
            {principal.name}
          </span>
          <span className="block text-[10px] text-fg-subtle">
            {principal.role_label} · {demo ? "Demo" : "Betrieb"}
          </span>
        </span>
        <ChevronDown className="h-3.5 w-3.5" aria-hidden />
      </button>
      <Popover open={open} onClose={() => setOpen(false)} className="w-80">
        <div className="border-b border-line px-4 py-3">
          <p className="truncate text-sm font-semibold text-fg">{principal.name}</p>
          <p className="text-xs text-fg-subtle">
            Rolle: {principal.role_label} ·{" "}
            {demo ? "Demo (eigene Sandbox, nicht gespeichert)" : "Betrieb (gespeicherte Daten)"}
          </p>
        </div>
        {demo && (
          <div className="border-b border-line px-2 py-2">
            <p className="flex items-center gap-1.5 px-2 pb-1 text-[11px] font-medium text-fg-subtle uppercase">
              <UserCog className="h-3.5 w-3.5" aria-hidden /> Rolle wechseln (Demo)
            </p>
            {ROLE_OPTIONS.map((r) => (
              <button
                key={r.value}
                type="button"
                disabled={busy !== null}
                onClick={() => void switchRole(r.value)}
                className={`flex w-full flex-col rounded-lg px-2 py-1.5 text-left hover:bg-surface-2 ${
                  principal.role === r.value ? "bg-accent-soft/50" : ""
                }`}
              >
                <span className="text-sm text-fg">{r.label}</span>
                <span className="text-[11px] text-fg-subtle">{r.hint}</span>
              </button>
            ))}
          </div>
        )}
        <ul className="py-1 text-sm">
          {(principal.permissions.includes("driver_app") || demo) && (
            <li>
              <Link
                href="/fahrer-app"
                onClick={() => setOpen(false)}
                className="flex items-center gap-2.5 px-4 py-2 text-fg-muted hover:bg-surface-2 hover:text-fg"
              >
                <Smartphone className="h-4 w-4" aria-hidden /> Fahrer-App öffnen
              </Link>
            </li>
          )}
          {!demo && (
            <li>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  setPwOpen(true);
                }}
                className="flex w-full items-center gap-2.5 px-4 py-2 text-left text-fg-muted hover:bg-surface-2 hover:text-fg"
              >
                <KeyRound className="h-4 w-4" aria-hidden /> Passwort ändern
              </button>
            </li>
          )}
          <li>
            <Link
              href="/anmelden"
              onClick={() => setOpen(false)}
              className="flex items-center gap-2.5 px-4 py-2 text-fg-muted hover:bg-surface-2 hover:text-fg"
            >
              <LogIn className="h-4 w-4" aria-hidden />
              {demo ? "Im Betrieb anmelden" : "Zur Demo wechseln"}
            </Link>
          </li>
          <li>
            <button
              type="button"
              onClick={() => logout()}
              className="flex w-full items-center gap-2.5 px-4 py-2 text-left text-fg-muted hover:bg-surface-2 hover:text-fg"
            >
              <LogOut className="h-4 w-4" aria-hidden /> Abmelden
            </button>
          </li>
        </ul>
      </Popover>
      <PasswordDialog open={pwOpen} onClose={() => setPwOpen(false)} />
    </div>
  );
}
