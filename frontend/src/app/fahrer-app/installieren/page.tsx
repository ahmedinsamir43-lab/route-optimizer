import type { Metadata, Viewport } from "next";

import { InstallApp } from "@/components/tms/InstallApp";

export const metadata: Metadata = { title: "Fahrer-App installieren" };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function Page() {
  return <InstallApp />;
}
