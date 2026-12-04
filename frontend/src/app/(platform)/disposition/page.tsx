import type { Metadata } from "next";
import { Suspense } from "react";

import { DispatchModule } from "@/components/modules/DispatchModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Disposition" };

export default function Page() {
  return (
    <RequirePermission permission="read">
      <Suspense>
        <DispatchModule />
      </Suspense>
    </RequirePermission>
  );
}
