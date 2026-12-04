import type { Metadata } from "next";
import { Suspense } from "react";

import { TmsDashboard } from "@/components/dashboard/TmsDashboard";
import { Skeleton } from "@/components/ui/States";

export const metadata: Metadata = { title: "Dashboard" };

function Loading() {
  return (
    <div className="flex flex-col gap-4 p-6" aria-busy="true">
      <Skeleton className="h-6 w-48" />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {Array.from({ length: 10 }, (_, i) => (
          <Skeleton key={i} className="h-[104px] rounded-2xl" />
        ))}
      </div>
      <Skeleton className="h-[460px] rounded-2xl" />
    </div>
  );
}

export default function DashboardPage() {
  return (
    <Suspense fallback={<Loading />}>
      <TmsDashboard />
    </Suspense>
  );
}
