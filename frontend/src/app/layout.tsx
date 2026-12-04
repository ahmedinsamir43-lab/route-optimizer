import type { Metadata, Viewport } from "next";
import "@fontsource-variable/inter";

import { ToastProvider } from "@/lib/tms/hooks";
import { SessionProvider } from "@/lib/tms/session";
import { DEFAULT_THEME, THEME_INIT_SCRIPT } from "@/lib/theme";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Transport Management", template: "%s · Transport Management" },
  description:
    "Disponenten-Plattform: Tourenplanung und -optimierung, Live-Überwachung, Kosten und Kennzahlen",
  applicationName: "TMS Demo",
  appleWebApp: { capable: true, title: "TMS Demo", statusBarStyle: "black-translucent" },
  icons: { apple: "/icons/apple-touch-icon.png" },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#080b14" },
    { media: "(prefers-color-scheme: light)", color: "#f4f6fb" },
  ],
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="de"
      data-theme={DEFAULT_THEME}
      suppressHydrationWarning
      className="h-full antialiased"
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="flex min-h-full flex-col">
        <SessionProvider>
          <ToastProvider>{children}</ToastProvider>
        </SessionProvider>
      </body>
    </html>
  );
}
