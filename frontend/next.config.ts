import path from "node:path";

import { loadEnvConfig } from "@next/env";
import type { NextConfig } from "next";

// Gemeinsame .env im übergeordneten Projektordner (route-optimizer/.env) laden.
// Werte aus frontend/.env* und bereits gesetzte Umgebungsvariablen haben Vorrang.
loadEnvConfig(path.resolve(process.cwd(), ".."));

const backendUrl = process.env.BACKEND_URL || "http://localhost:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  env: {
    // Für die lokale Entwicklung genügt ein Schlüssel. Für den Betrieb einen eigenen,
    // auf HTTP-Referrer beschränkten Browser-Schlüssel setzen (siehe README).
    NEXT_PUBLIC_GOOGLE_MAPS_API_KEY:
      process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY || process.env.GOOGLE_MAPS_API_KEY || "",
    NEXT_PUBLIC_GOOGLE_MAP_ID: process.env.NEXT_PUBLIC_GOOGLE_MAP_ID || "",
  },
  async rewrites() {
    // Browser ruft /api/* auf derselben Origin auf; Next.js leitet an FastAPI weiter.
    return [{ source: "/api/:path*", destination: `${backendUrl}/api/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
