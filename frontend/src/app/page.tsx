import { connection } from "next/server";
import { Suspense } from "react";

import { Dashboard } from "@/components/Dashboard";
import { ThemeToggle } from "@/components/ThemeToggle";

/**
 * Liest die Browser-Konfiguration zur Laufzeit (nicht zur Build-Zeit), damit ein
 * Container-Image in jeder Umgebung mit eigenen Schlüsseln betrieben werden kann.
 */
async function RuntimeDashboard() {
  await connection();
  const mapsApiKey =
    process.env.MAPS_BROWSER_API_KEY ||
    process.env.GOOGLE_MAPS_API_KEY ||
    process.env.LOCAL_MAPS_API_KEY ||
    "";
  const mapId = process.env.MAPS_MAP_ID || process.env.LOCAL_MAPS_MAP_ID || "DEMO_MAP_ID";
  return <Dashboard mapsApiKey={mapsApiKey} mapId={mapId} />;
}

function LoadingState() {
  return (
    <div className="mx-auto w-full max-w-[1600px] p-4 text-sm text-fg-subtle" aria-busy="true">
      Wird geladen …
    </div>
  );
}

export default function Home() {
  return (
    <main className="flex min-h-full flex-1 flex-col xl:h-dvh xl:min-h-0 xl:flex-none xl:overflow-hidden">
      <header className="shrink-0 border-b border-line bg-surface">
        <div className="mx-auto flex w-full max-w-[1600px] items-center gap-3 px-4 py-2">
          <h1 className="text-base font-semibold text-fg">Routenoptimierung</h1>
          <p className="hidden text-sm text-fg-subtle sm:block">
            Reihenfolgeoptimierung nach Zeit, Strecke oder Gesamtkosten
          </p>
          <ThemeToggle />
        </div>
      </header>
      <Suspense fallback={<LoadingState />}>
        <RuntimeDashboard />
      </Suspense>
    </main>
  );
}
