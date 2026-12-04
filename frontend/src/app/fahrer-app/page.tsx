import type { Metadata, Viewport } from "next";

import { DriverApp } from "@/components/modules/DriverApp";

export const metadata: Metadata = { title: "Fahrer-App" };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function Page() {
  return <DriverApp />;
}
