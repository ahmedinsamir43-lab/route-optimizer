"use client";

import { LiveAlerts } from "./LiveAlerts";
import { Loader2, LogIn, Menu, Plus, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { ErrorState } from "@/components/ui/States";
import { t } from "@/i18n";
import { TmsDataProvider } from "@/lib/tms/data";
import { useSession, type Permission } from "@/lib/tms/session";
import { usePersistentState } from "@/lib/usePersistentState";
import { GlobalSearch } from "./GlobalSearch";
import { NotificationCenter } from "./NotificationCenter";
import { ProfileMenu } from "./ProfileMenu";
import { Sidebar } from "./Sidebar";
import { SimControls } from "./SimControls";
import { SystemStatus } from "./SystemStatus";

function WorkspaceBadge() {
  const { principal } = useSession();
  if (!principal) return null;
  const demo = principal.workspace === "demo";
  return (
    <span
      title={
        demo
          ? "Demo: simulierte Daten in einer eigenen Sandbox, Änderungen werden nicht gespeichert"
          : "Betrieb: gespeicherte Produktivdaten, getrennt von der Demo"
      }
      className={`hidden rounded-md border px-1.5 py-0.5 text-[10px] font-semibold tracking-wide uppercase sm:inline ${
        demo
          ? "border-violet/40 bg-violet-soft text-violet-text"
          : "border-good-line bg-good-soft text-good-text"
      }`}
    >
      {demo ? "Demo" : "Betrieb"}
    </span>
  );
}

function Topbar({ onMenu }: { onMenu: () => void }) {
  const { can } = useSession();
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
        <WorkspaceBadge />
        <SimControls />
        <SystemStatus />
        <NotificationCenter />
        <ThemeToggle />
        {can("orders") && (
          <Link
            href="/auftraege?neu=1"
            className="hidden h-9 items-center gap-1.5 rounded-xl bg-accent px-3 text-xs font-semibold text-on-accent shadow-sm transition hover:bg-accent-hover sm:flex"
          >
            <Plus className="h-4 w-4" aria-hidden />
            {t("top.newOrder")}
          </Link>
        )}
        <ProfileMenu />
      </div>
    </header>
  );
}

/** Wartet auf die Sitzung; Fahrer werden zur Fahrer-App geleitet. */
function SessionGate({ children }: { children: React.ReactNode }) {
  const { ready, principal, error, retry } = useSession();
  const router = useRouter();
  const role = principal?.role;
  useEffect(() => {
    if (role === "driver") router.replace("/fahrer-app");
    else if (ready && !principal && !error) router.replace("/anmelden");
  }, [role, ready, principal, error, router]);
  if (error && !principal) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-3 p-6">
        <ErrorState message={`Anmeldung nicht möglich: ${error}`} onRetry={retry} />
        <Link href="/anmelden" className="text-sm text-accent-text hover:underline">
          Zur Anmeldung
        </Link>
      </div>
    );
  }
  if (!ready || !principal || role === "driver") {
    return (
      <div className="flex min-h-dvh items-center justify-center gap-2 text-sm text-fg-subtle">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Sitzung wird geöffnet …
      </div>
    );
  }
  return <>{children}</>;
}

/** Hinweis für Seiten, auf die die aktuelle Rolle keinen Zugriff hat. */
export function RequirePermission({
  permission,
  children,
}: {
  permission: Permission;
  children: React.ReactNode;
}) {
  const { can, principal } = useSession();
  if (can(permission)) return <>{children}</>;
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-16 text-center">
      <ShieldAlert className="h-6 w-6 text-warn-text" aria-hidden />
      <p className="text-sm font-medium text-fg">Kein Zugriff</p>
      <p className="max-w-md text-xs text-fg-subtle">
        Die Rolle „{principal?.role_label}“ hat keine Berechtigung für diesen Bereich.
        {principal?.workspace === "demo" &&
          " In der Demo können Sie die Rolle im Profilmenü wechseln."}
      </p>
      <Link
        href="/anmelden"
        className="mt-2 inline-flex items-center gap-1.5 text-xs text-accent-text hover:underline"
      >
        <LogIn className="h-3.5 w-3.5" aria-hidden /> Anmeldung
      </Link>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <SessionGate>
      <ShellLayout>{children}</ShellLayout>
    </SessionGate>
  );
}

function ShellLayout({ children }: { children: React.ReactNode }) {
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
      <LiveAlerts />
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
