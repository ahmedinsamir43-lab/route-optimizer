"use client";

import { ChevronDown, LogIn, ShieldCheck } from "lucide-react";
import { useState } from "react";

import { Popover } from "@/components/ui/Overlay";
import { PhaseBadge } from "@/components/ui/Pill";
import { t } from "@/i18n";

/**
 * Benutzerprofil. Anmeldung und Rollen sind vorbereitet, aber noch nicht umgesetzt
 * (Phase 6); bis dahin arbeitet die Oberfläche als Demo-Disponent ohne Anmeldung.
 */
export function ProfileMenu() {
  const [open, setOpen] = useState(false);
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
          DP
        </span>
        <span className="hidden text-left leading-tight 2xl:block">
          <span className="block text-xs font-medium text-fg">Demo-Disponent</span>
          <span className="block text-[10px] text-fg-subtle">Disposition</span>
        </span>
        <ChevronDown className="h-3.5 w-3.5" aria-hidden />
      </button>
      <Popover open={open} onClose={() => setOpen(false)} className="w-72">
        <div className="border-b border-line px-4 py-3">
          <p className="text-sm font-semibold text-fg">Demo-Disponent</p>
          <p className="text-xs text-fg-subtle">Rolle: Disponent · ohne Anmeldung (Demo)</p>
        </div>
        <ul className="py-1 text-sm">
          <li className="flex items-center gap-2.5 px-4 py-2 text-fg-subtle">
            <ShieldCheck className="h-4 w-4" aria-hidden />
            <span className="flex-1">Rollen & Berechtigungen</span>
            <PhaseBadge phase={6} />
          </li>
          <li className="flex items-center gap-2.5 px-4 py-2 text-fg-subtle">
            <LogIn className="h-4 w-4" aria-hidden />
            <span className="flex-1">Anmeldung</span>
            <PhaseBadge phase={6} />
          </li>
        </ul>
      </Popover>
    </div>
  );
}
