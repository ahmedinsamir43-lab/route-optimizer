import type { Metadata } from "next";
import { Suspense } from "react";

import { ControlTowerModule } from "@/components/modules/ControlTowerModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Control Tower" };

export default function Page() {
  return (
    <RequirePermission permission="read">
      <Suspense>
        <ControlTowerModule />
      </Suspense>
    </RequirePermission>
  );
}
