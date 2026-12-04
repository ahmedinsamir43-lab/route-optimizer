import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { Dashboard } from "@/components/Dashboard";
import { PageHeader } from "@/components/shell/AppShell";
import { Skeleton } from "@/components/ui/States";

export const metadata: Metadata = { title: "Tourenplanung & Optimierung" };

/**
 * Bestehender Routenoptimierer als Modul der Plattform (unverändert in Funktion und
 * Berechnung). Browser-Konfiguration wird zur Laufzeit gelesen, damit ein Container-Image
 * in jeder Umgebung mit eigenen Schlüsseln betrieben werden kann.
 */
async function RuntimeOptimizer() {
  await connection();
  const mapsApiKey =
    process.env.MAPS_BROWSER_API_KEY ||
    process.env.GOOGLE_MAPS_API_KEY ||
    process.env.LOCAL_MAPS_API_KEY ||
    "";
  const mapId = process.env.MAPS_MAP_ID || process.env.LOCAL_MAPS_MAP_ID || "DEMO_MAP_ID";
  return <Dashboard mapsApiKey={mapsApiKey} mapId={mapId} />;
}

export default function PlanningPage() {
  return (
    <>
      <PageHeader
        title="Tourenplanung & Optimierung"
        description="Reihenfolgeoptimierung nach Zeit, Strecke oder Gesamtkosten mit Zeitfenstern, Lenk- und Ruhezeiten und Live-Verkehr (Google Routes API)"
      />
      <Suspense
        fallback={
          <div className="px-6" aria-busy="true">
            <Skeleton className="h-[520px] rounded-2xl" />
          </div>
        }
      >
        <RuntimeOptimizer />
      </Suspense>
    </>
  );
}
