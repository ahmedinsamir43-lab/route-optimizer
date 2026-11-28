import { Dashboard } from "@/components/Dashboard";

export default function Home() {
  return (
    <main className="flex min-h-full flex-1 flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex w-full max-w-[1600px] items-baseline gap-3 px-4 py-3">
          <h1 className="text-lg font-semibold text-slate-900">Routenoptimierung</h1>
          <p className="text-sm text-slate-500">
            Reihenfolgeoptimierung nach Zeit, Strecke oder Gesamtkosten
          </p>
        </div>
      </header>
      <Dashboard />
    </main>
  );
}
