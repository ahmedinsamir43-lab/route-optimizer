import type { MetadataRoute } from "next";

/** Web-App-Manifest: macht die Plattform auf Android/iOS als App installierbar (PWA). */
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "TMS Fahrer-App",
    short_name: "TMS Fahrer",
    description:
      "Disposition, Tourenplanung, Control Tower und Fahrer-App mit simulierten Demodaten",
    lang: "de",
    start_url: "/fahrer-app",
    scope: "/",
    display: "standalone",
    orientation: "any",
    background_color: "#080b14",
    theme_color: "#080b14",
    categories: ["business", "productivity"],
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      {
        src: "/icons/icon-maskable-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
    shortcuts: [
      {
        name: "Fahrer-App",
        url: "/fahrer-app",
        icons: [{ src: "/icons/icon-192.png", sizes: "192x192" }],
      },
      {
        name: "Disposition",
        url: "/disposition",
        icons: [{ src: "/icons/icon-192.png", sizes: "192x192" }],
      },
    ],
  };
}
