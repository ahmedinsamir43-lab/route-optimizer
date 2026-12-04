"use client";

import { Menu, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { t } from "@/i18n";
import { TmsDataProvider, useTms } from "@/lib/tms/data";
import { usePersistentState } from "@/lib/usePersistentState";
import { GlobalSearch } from "./GlobalSearch";
import { LiveClock } from "./LiveClock";
import { NotificationCenter } from "./NotificationCenter";
import { ProfileMenu } from "./ProfileMenu";
import { Sidebar } from "./Sidebar";
import { SystemStatus } from "./SystemStatus";

function Topbar({ onMenu }: { onMenu: () => void }) {
  const { overview, updatedAt } = useTms();
  return (
    <header className="glass sticky top-0 z-[900] flex h-14 items-center gap-2 border-b border-line px-3 sm:gap-3 sm:px-5">
      <button
        type="button"
        onClick={onMenu}
        aria-label="Navigation öffnen"
        className="flex h-9 w-9 items-center justify-center rounded-xl border border-line text-fg-muted hover:bg-surface-2 lg:hidden"
      >
        <Menu className="h-4 w-4" aria-hidden />
      </button>
      <GlobalSearch />
      <div className="ml-auto flex items-center gap-2">
        <LiveClock
          simNowIso={overview?.meta.now}
          syncedAt={updatedAt}
          speed={overview?.meta.clock.speed}
          simulated={overview?.meta.simulated ?? true}
        />
        <SystemStatus />
        <NotificationCenter />
        <ThemeToggle />
        <Link
          href="/auftraege"
          title="Auftragsmanagement folgt in Phase 2"
          className="hidden h-9 items-center gap-1.5 rounded-xl bg-accent px-3 text-xs font-semibold text-on-accent shadow-sm transition hover:bg-accent-hover sm:flex"
        >
          <Plus className="h-4 w-4" aria-hidden />
          {t("top.newOrder")}
        </Link>
        <ProfileMenu />
      </div>
    </header>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [collapsed, setCollapsed] = usePersistentState("tms:sidebar-collapsed", false);
  const [mobileOpen, setMobileOpen] = useState(false);
  return (
    <TmsDataProvider>
      <div className="flex min-h-dvh">
        <Sidebar
          collapsed={collapsed}
          onToggle={() => setCollapsed(!collapsed)}
          mobileOpen={mobileOpen}
          onNavigate={() => setMobileOpen(false)}
        />
        {mobileOpen && (
          <div
            className="fixed inset-0 z-[950] bg-black/50 lg:hidden"
            onClick={() => setMobileOpen(false)}
            aria-hidden
          />
        )}
        <div className="flex min-w-0 flex-1 flex-col">
          <Topbar onMenu={() => setMobileOpen(true)} />
          <main className="min-w-0 flex-1">{children}</main>
        </div>
      </div>
    </TmsDataProvider>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end gap-3 px-4 pt-5 pb-3 sm:px-6">
      <div className="min-w-0">
        <h1 className="text-lg font-semibold tracking-tight text-fg">{title}</h1>
        {description && <div className="mt-0.5 text-xs text-fg-subtle">{description}</div>}
      </div>
      {actions && <div className="ml-auto flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
