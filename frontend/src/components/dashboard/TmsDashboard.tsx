"use client";

import { Bell, Map as MapIcon, Table2, Users, Wallet, Zap } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useRef, useState } from "react";

import { NotificationList } from "@/components/shell/NotificationCenter";
import { PageHeader } from "@/components/shell/AppShell";
import { Card } from "@/components/ui/Card";
import { Pill, SimulatedBadge } from "@/components/ui/Pill";
import { ErrorState, Skeleton } from "@/components/ui/States";
import { t, type MessageKey } from "@/i18n";
import { useTms } from "@/lib/tms/data";
import { downloadCsv } from "@/lib/tms/export";
import { fmt } from "@/lib/tms/format";
import { formatKpiValue } from "@/lib/tms/kpiMeta";
import { DriverOverview } from "./DriverOverview";
import { FinancePanel } from "./FinancePanel";
import { FleetMap } from "./FleetMap";
import { KpiGrid } from "./KpiGrid";
import { QuickActions } from "./QuickActions";
import { TourDrawer } from "./TourDrawer";
import { ToursTable, exportTours, type TourFilter } from "./ToursTable";

const dayFmt = new Intl.DateTimeFormat("de-DE", {
  weekday: "long",
  day: "2-digit",
  month: "long",
  year: "numeric",
});

/** Hook: ausgewählte Tour als URL-Zustand (?tour=…), teilbar und mit Zurück-Taste nutzbar. */
export function useSelectedTour() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const selected = params.get("tour");
  const select = useCallback(
    (id: string | null) => {
      const next = new URLSearchParams(params.toString());
      if (id) next.set("tour", id);
      else next.delete("tour");
      const qs = next.toString();
      router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
    },
    [params, router, pathname],
  );
  return [selected, select] as const;
}

export function TmsDashboard() {
  const { overview, error, loading, updatedAt, refresh } = useTms();
  const [selected, select] = useSelectedTour();
  const [filter, setFilter] = useState<TourFilter>("all");
  const [drawerOpen, setDrawerOpen] = useState(true);
  const tableRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<HTMLDivElement>(null);
  const router = useRouter();

  const openTour = useCallback(
    (id: string | null) => {
      setDrawerOpen(id !== null);
      select(id);
    },
    [select],
  );
  const selectOnMap = useCallback((id: string | null) => select(id), [select]);

  const showCritical = () => {
    setFilter("critical");
    tableRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const exportReport = () => {
    if (!overview) return;
    exportTours(overview.tours, overview.meta.day);
    downloadCsv(`kennzahlen-${overview.meta.day}.csv`, [
      ["Kennzahl", "Wert", "Soll/Ziel", "Veränderung ggü. Vortag", "Datenquelle"],
      ...overview.kpis.map((k) => [
        t(`kpi.${k.id}` as MessageKey),
        formatKpiValue(k),
        k.plan !== null
          ? formatKpiValue({ unit: k.unit, value: k.plan })
          : k.target !== null
            ? formatKpiValue({ unit: k.unit, value: k.target })
            : "",
        k.delta ? k.delta.absolute : "",
        overview.meta.simulated ? "Demo (simuliert)" : "Produktiv",
      ]),
    ]);
  };

  if (error && !overview) {
    return (
      <div className="p-6">
        <ErrorState message={`Daten konnten nicht geladen werden: ${error}`} onRetry={refresh} />
      </div>
    );
  }

  const row = overview?.tours.find((x) => x.id === selected) ?? null;
  const critical = overview?.notifications.filter((n) => n.severity !== "info") ?? [];

  return (
    <>
      <PageHeader
        title={t("nav.dashboard")}
        description={
          overview ? (
            <span className="flex flex-wrap items-center gap-2">
              Betriebstag {dayFmt.format(new Date(`${overview.meta.day}T12:00:00`))}
              {overview.meta.simulated && (
                <>
                  <SimulatedBadge />
                  <span>Fiktive Unternehmen, Personen und Fahrzeuge; Positionen simuliert.</span>
                </>
              )}
            </span>
          ) : (
            "Wird geladen …"
          )
        }
        actions={
          error ? (
            <Pill tone="warn">Aktualisierung fehlgeschlagen – zeige letzten Stand</Pill>
          ) : updatedAt ? (
            <span className="text-[11px] text-fg-subtle">
              Stand {fmt.clock(overview?.meta.now)} Uhr (Simulation)
            </span>
          ) : null
        }
      />
      <div className="flex flex-col gap-4 px-4 pb-8 sm:px-6">
        <KpiGrid
          kpis={overview?.kpis}
          day={overview?.meta.day}
          loading={loading}
          onAction={(action) => {
            if (action === "critical") showCritical();
            else if (action === "orders") router.push("/auftraege");
            else {
              setFilter("active");
              tableRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
            }
          }}
        />

        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12 [&>*]:min-w-0">
          <div ref={mapRef} className="scroll-mt-20 xl:col-span-8">
            <Card
              title="Live-Karte"
              icon={MapIcon}
              subtitle={
                overview
                  ? `${overview.tours.filter((x) => x.status === "in_progress" || x.status === "aborted").length} Fahrzeuge unterwegs`
                  : undefined
              }
              bodyClassName="overflow-hidden rounded-b-2xl"
              actions={
                selected ? (
                  <button
                    type="button"
                    onClick={() => openTour(null)}
                    className="rounded-lg px-2 py-1 text-xs text-fg-subtle hover:bg-surface-2 hover:text-fg"
                  >
                    Auswahl aufheben
                  </button>
                ) : null
              }
            >
              {overview ? (
                <FleetMap
                  tours={overview.tours}
                  vehicles={overview.vehicles}
                  depots={overview.depots}
                  now={overview.meta.now}
                  selectedTourId={selected}
                  onSelectTour={(id) => {
                    selectOnMap(id);
                    setDrawerOpen(true);
                  }}
                />
              ) : (
                <Skeleton className="h-[460px] rounded-none" />
              )}
            </Card>
          </div>
          <div className="flex flex-col gap-4 xl:col-span-4">
            <Card
              title="Ereignisse"
              icon={Bell}
              subtitle="Regelbasierte Früherkennung"
              actions={
                critical.length > 0 ? (
                  <Pill tone={critical.some((n) => n.severity === "critical") ? "bad" : "warn"}>
                    {critical.length} offen
                  </Pill>
                ) : null
              }
              bodyClassName="max-h-[300px] overflow-y-auto"
            >
              {overview ? (
                <NotificationList
                  compact
                  items={overview.notifications}
                  onOpen={(n) => n.tour_id && openTour(n.tour_id)}
                />
              ) : (
                <div className="p-4">
                  <Skeleton className="h-40" />
                </div>
              )}
            </Card>
            <Card title="Schnellzugriffe" icon={Zap} bodyClassName="">
              <QuickActions onShowCritical={showCritical} onExport={exportReport} />
            </Card>
          </div>

          <div ref={tableRef} className="scroll-mt-20 xl:col-span-12">
            <Card
              title="Touren heute"
              icon={Table2}
              subtitle="Anklicken öffnet die Detailansicht; Auswahl für Export und Neuoptimierung"
              bodyClassName=""
            >
              {overview ? (
                <ToursTable
                  tours={overview.tours}
                  day={overview.meta.day}
                  filter={filter}
                  onFilter={setFilter}
                  onOpen={(id) => openTour(id)}
                  selectedId={selected}
                />
              ) : (
                <div className="p-4">
                  <Skeleton className="h-72" />
                </div>
              )}
            </Card>
          </div>

          <div className="xl:col-span-5">
            <Card title="Fahrer live" icon={Users} bodyClassName="">
              {overview ? (
                <DriverOverview
                  drivers={overview.drivers}
                  now={overview.meta.now}
                  onOpenTour={(id) => openTour(id)}
                />
              ) : (
                <div className="p-4">
                  <Skeleton className="h-72" />
                </div>
              )}
            </Card>
          </div>
          <div className="xl:col-span-7">
            <Card
              title="Finanzen"
              icon={Wallet}
              subtitle="Transportkosten, Umsatz und Deckungsbeitrag"
              bodyClassName=""
            >
              {overview ? (
                <FinancePanel day={overview.meta.day} refreshKey={updatedAt} />
              ) : (
                <div className="p-4">
                  <Skeleton className="h-72" />
                </div>
              )}
            </Card>
          </div>
        </div>
      </div>
      {row && drawerOpen && (
        <TourDrawer
          row={row}
          refreshKey={updatedAt}
          onClose={() => setDrawerOpen(false)}
          onShowOnMap={() => {
            setDrawerOpen(false);
            mapRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
          }}
        />
      )}
    </>
  );
}
