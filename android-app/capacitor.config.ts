import type { CapacitorConfig } from "@capacitor/cli";

/**
 * Die App lädt die Fahrer-App der bereitgestellten Webapp (Cloud Run). Änderungen an der
 * Webapp erreichen die App damit ohne neue APK. Andere Adresse beim Build:
 *   TMS_APP_URL=https://… npm run build:debug
 */
const APP_URL = process.env.TMS_APP_URL || "https://route-optimizer-t7az2hr33q-ey.a.run.app";

const config: CapacitorConfig = {
  appId: "de.tmsdemo.fahrer",
  appName: "TMS Fahrer",
  webDir: "www",
  server: {
    url: `${APP_URL.replace(/\/$/, "")}/fahrer-app`,
    cleartext: false,
    errorPath: "offline.html",
  },
  android: {
    allowMixedContent: false,
    backgroundColor: "#080b14",
  },
};

export default config;
