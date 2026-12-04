import type { Metadata } from "next";
import { Suspense } from "react";

import { CustomersModule } from "@/components/modules/CustomersModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Kunden & Finanzen" };

export default function Page() {
  return (
    <RequirePermission permission="read">
      <Suspense>
        <CustomersModule />
      </Suspense>
    </RequirePermission>
  );
}
