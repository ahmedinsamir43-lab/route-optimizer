import type { Metadata } from "next";
import { Suspense } from "react";

import { AnalyticsModule } from "@/components/modules/AnalyticsModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Analytics & Statistik" };

export default function Page() {
  return (
    <RequirePermission permission="finance">
      <Suspense>
        <AnalyticsModule />
      </Suspense>
    </RequirePermission>
  );
}
