import type { Metadata } from "next";

import { LoginPage } from "@/components/modules/LoginPage";

export const metadata: Metadata = { title: "Anmeldung" };

export default function Page() {
  return <LoginPage />;
}
