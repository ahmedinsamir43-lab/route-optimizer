import type { Metadata } from "next";
import { Suspense } from "react";

import { SettingsModule } from "@/components/modules/SettingsModule";
import { RequirePermission } from "@/components/shell/AppShell";

export const metadata: Metadata = { title: "Einstellungen" };

export default function Page() {
  return (
    <RequirePermission permission="read">
      <Suspense>
        <SettingsModule />
      </Suspense>
    </RequirePermission>
  );
}
