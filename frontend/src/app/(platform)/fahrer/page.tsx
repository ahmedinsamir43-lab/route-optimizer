import type { Metadata } from "next";
import { Suspense } from "react";

import { DriversModule } from "@/components/modules/DriversModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Fahrer" };

export default function Page() {
  return (
    <RequirePermission permission="read">
      <Suspense>
        <DriversModule />
      </Suspense>
    </RequirePermission>
  );
}
