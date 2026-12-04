"use client";

import {
  AlertOctagon,
  CalendarRange,
  FileDown,
  PlusCircle,
  Route as RouteIcon,
  UserPlus,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";

import { PhaseBadge } from "@/components/ui/Pill";

interface Action {
  label: string;
  icon: LucideIcon;
  href?: string;
  onClick?: () => void;
  phase?: number;
  hint: string;
}

export function QuickActions({
  onShowCritical,
  onExport,
}: {
  onShowCritical: () => void;
  onExport: () => void;
}) {
  const actions: Action[] = [
    {
      label: "Neuen Auftrag erstellen",
      icon: PlusCircle,
      href: "/auftraege",
      phase: 2,
      hint: "Auftragsmanagement (Phase 2)",
    },
    {
      label: "Tour optimieren",
      icon: RouteIcon,
      href: "/tourenplanung",
      hint: "Routenoptimierer öffnen",
    },
    {
      label: "Fahrer zuweisen",
      icon: UserPlus,
      href: "/disposition",
      phase: 2,
      hint: "Disposition (Phase 2)",
    },
    {
      label: "Kritische Touren anzeigen",
      icon: AlertOctagon,
      onClick: onShowCritical,
      hint: "Tabelle filtern",
    },
    {
      label: "Tagesplanung öffnen",
      icon: CalendarRange,
      href: "/disposition",
      phase: 2,
      hint: "Disposition (Phase 2)",
    },
    {
      label: "Bericht exportieren",
      icon: FileDown,
      onClick: onExport,
      hint: "Touren und Kennzahlen als CSV",
    },
  ];
  const cls =
    "group flex items-center gap-2.5 rounded-xl border border-line bg-surface-2/50 px-3 py-2.5 text-left text-xs font-medium text-fg transition hover:border-line-strong hover:bg-surface-2";
  return (
    <div className="grid grid-cols-2 gap-2 p-3">
      {actions.map((a) => {
        const content = (
          <>
            <a.icon className="h-4 w-4 shrink-0 text-accent-text" aria-hidden />
            <span className="min-w-0 flex-1 leading-tight">{a.label}</span>
            {a.phase && <PhaseBadge phase={a.phase} />}
          </>
        );
        return a.href ? (
          <Link key={a.label} href={a.href} className={cls} title={a.hint}>
            {content}
          </Link>
        ) : (
          <button key={a.label} type="button" onClick={a.onClick} className={cls} title={a.hint}>
            {content}
          </button>
        );
      })}
    </div>
  );
}
