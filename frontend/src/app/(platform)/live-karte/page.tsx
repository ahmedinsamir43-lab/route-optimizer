import type { Metadata } from "next";
import { Suspense } from "react";

import { LiveMapView } from "@/components/dashboard/LiveMapView";
import { Skeleton } from "@/components/ui/States";

export const metadata: Metadata = { title: "Live-Karte" };

export default function LiveMapPage() {
  return (
    <Suspense fallback={<Skeleton className="m-6 h-[70vh] rounded-2xl" />}>
      <LiveMapView />
    </Suspense>
  );
}
