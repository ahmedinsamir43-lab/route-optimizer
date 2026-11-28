import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import type { NextConfig } from "next";

/**
 * Lokale Entwicklung: Google-Schlüssel aus route-optimizer/.env oder backend/.env lesen,
 * damit ein einmal eingetragener Schlüssel auch die Karte im Frontend freischaltet.
 * Im Container existieren diese Dateien nicht; dort gelten die Laufzeitvariablen
 * MAPS_BROWSER_API_KEY bzw. GOOGLE_MAPS_API_KEY (siehe src/app/page.tsx).
 */
function readDotenv(file: string): Record<string, string> {
  if (!existsSync(file)) return {};
  const values: Record<string, string> = {};
  for (const line of readFileSync(file, "utf8").split(/\r?\n/)) {
    const match = line.match(/^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
    if (!match) continue;
    const [, key, raw] = match;
    if (key) values[key] = (raw ?? "").replace(/^(['"])(.*)\1$/, "$2");
  }
  return values;
}

const root = path.resolve(process.cwd(), "..");
const localEnv = {
  ...readDotenv(path.join(root, "backend", ".env")),
  ...readDotenv(path.join(root, ".env")),
};
const localMapsKey = localEnv.MAPS_BROWSER_API_KEY || localEnv.GOOGLE_MAPS_API_KEY || "";

const nextConfig: NextConfig = {
  // Eigenständiger Server unter .next/standalone für das Container-Image
  output: "standalone",
  // Projektwurzel festlegen, damit server.js direkt unter .next/standalone liegt
  outputFileTracingRoot: process.cwd(),
  turbopack: {
    root: process.cwd(),
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  // Nur gesetzt, wenn lokal eine .env mit Schlüssel existiert (nie im Container-Build)
  env: localMapsKey
    ? { LOCAL_MAPS_API_KEY: localMapsKey, LOCAL_MAPS_MAP_ID: localEnv.MAPS_MAP_ID ?? "" }
    : {},
};

export default nextConfig;
