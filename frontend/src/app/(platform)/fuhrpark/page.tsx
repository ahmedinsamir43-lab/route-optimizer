import type { Metadata } from "next";
import { Suspense } from "react";

import { FleetModule } from "@/components/modules/FleetModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Fuhrpark" };

export default function Page() {
  return (
    <RequirePermission permission="read">
      <Suspense>
        <FleetModule />
      </Suspense>
    </RequirePermission>
  );
}
