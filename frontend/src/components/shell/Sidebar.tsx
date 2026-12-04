"use client";

import { ChevronsLeft, ChevronsRight } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { PhaseBadge } from "@/components/ui/Pill";
import { t } from "@/i18n";
import { MODULES } from "@/lib/modules";

export function LogoMark() {
  return (
    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-accent to-violet shadow-sm">
      <svg viewBox="0 0 24 24" className="h-4.5 w-4.5" fill="none" aria-hidden>
        <path
          d="M4 17.5c3-0.5 4-4.5 7-5s4.5 2.5 9-5"
          stroke="white"
          strokeWidth="2.2"
          strokeLinecap="round"
        />
        <circle cx="4" cy="17.5" r="2" fill="white" />
        <circle cx="20" cy="7.5" r="2" fill="white" />
      </svg>
    </span>
  );
}

export function Sidebar({
  collapsed,
  onToggle,
  mobileOpen,
  onNavigate,
}: {
  collapsed: boolean;
  onToggle: () => void;
  mobileOpen: boolean;
  onNavigate: () => void;
}) {
  const pathname = usePathname();
  return (
    <aside
      aria-label="Hauptnavigation"
      className={`glass fixed inset-y-0 left-0 z-[1000] flex flex-col border-r border-line transition-[width,transform] duration-200 lg:sticky lg:top-0 lg:h-dvh lg:translate-x-0 ${
        collapsed ? "lg:w-[68px]" : "lg:w-60"
      } w-64 ${mobileOpen ? "translate-x-0" : "-translate-x-full"}`}
    >
      <div
        className={`flex h-14 items-center gap-2.5 px-4 ${collapsed ? "lg:justify-center lg:px-0" : ""}`}
      >
        <LogoMark />
        <div className={`min-w-0 leading-tight ${collapsed ? "lg:hidden" : ""}`}>
          <p className="truncate text-sm font-semibold text-fg">{t("app.name")}</p>
          <p className="truncate text-[11px] text-fg-subtle">{t("app.tagline")}</p>
        </div>
      </div>
      <nav className="flex-1 overflow-y-auto px-2.5 py-2">
        <ul className="flex flex-col gap-0.5">
          {MODULES.map((m) => {
            const active = m.href === "/" ? pathname === "/" : pathname.startsWith(m.href);
            const Icon = m.icon;
            return (
              <li key={m.href}>
                <Link
                  href={m.href}
                  onClick={onNavigate}
                  aria-current={active ? "page" : undefined}
                  title={collapsed ? t(m.label) : undefined}
                  className={`group flex items-center gap-3 rounded-xl px-2.5 py-2 text-[13px] font-medium transition ${
                    active
                      ? "bg-accent-soft text-fg ring-1 ring-accent/25"
                      : "text-fg-muted hover:bg-surface-2 hover:text-fg"
                  } ${collapsed ? "lg:justify-center lg:px-0" : ""}`}
                >
                  <Icon
                    className={`h-[18px] w-[18px] shrink-0 ${active ? "text-accent-text" : "text-fg-subtle group-hover:text-fg-muted"}`}
                    aria-hidden
                  />
                  <span className={`min-w-0 flex-1 truncate ${collapsed ? "lg:hidden" : ""}`}>
                    {t(m.label)}
                  </span>
                  {!m.available && (
                    <span className={collapsed ? "lg:hidden" : ""}>
                      <PhaseBadge phase={m.phase} />
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="hidden border-t border-line p-2.5 lg:block">
        <button
          type="button"
          onClick={onToggle}
          aria-label={collapsed ? t("nav.expand") : t("nav.collapse")}
          title={collapsed ? t("nav.expand") : t("nav.collapse")}
          className={`flex w-full items-center gap-2 rounded-xl px-2.5 py-2 text-xs text-fg-subtle hover:bg-surface-2 hover:text-fg ${collapsed ? "justify-center" : ""}`}
        >
          {collapsed ? (
            <ChevronsRight className="h-4 w-4" aria-hidden />
          ) : (
            <>
              <ChevronsLeft className="h-4 w-4" aria-hidden />
              {t("nav.collapse")}
            </>
          )}
        </button>
      </div>
    </aside>
  );
}
