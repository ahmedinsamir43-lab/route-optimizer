import type { Metadata } from "next";
import { Suspense } from "react";

import { OrdersModule } from "@/components/modules/OrdersModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Auftragsmanagement" };

export default function OrdersPage() {
  return (
    <RequirePermission permission="read">
      <Suspense>
        <OrdersModule />
      </Suspense>
    </RequirePermission>
  );
}
