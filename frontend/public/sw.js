/*
 * Service Worker der Fahrer-App: Start ohne Verbindung (Funkloch, Tiefgarage).
 *
 * - Seite /fahrer-app: Netz zuerst, bei fehlender Verbindung die zuletzt geladene Fassung.
 * - Statische Dateien (/_next/static, /icons): aus dem Zwischenspeicher (Dateinamen mit Hash).
 * - Schnittstellen (/api/...) werden nie zwischengespeichert; die App puffert Rückmeldungen
 *   selbst (Offline-Puffer) und zeigt die zuletzt geladenen Touren aus dem Gerätespeicher.
 */
const CACHE = "tms-fahrer-v1";
const PAGES = ["/fahrer-app"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(PAGES))
      .catch(() => undefined)
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

function isDriverPage(url) {
  return url.pathname === "/fahrer-app" || url.pathname.startsWith("/fahrer-app/");
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;

  if (request.mode === "navigate") {
    if (!isDriverPage(url)) return;
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE).then((cache) => cache.put(url.pathname, copy));
          }
          return response;
        })
        .catch(() =>
          caches
            .match(url.pathname)
            .then((hit) => hit || caches.match("/fahrer-app"))
            .then((hit) => hit || Response.error()),
        ),
    );
    return;
  }

  if (url.pathname.startsWith("/_next/static/") || url.pathname.startsWith("/icons/")) {
    event.respondWith(
      caches.match(request).then(
        (hit) =>
          hit ||
          fetch(request).then((response) => {
            if (response.ok) {
              const copy = response.clone();
              caches.open(CACHE).then((cache) => cache.put(request, copy));
            }
            return response;
          }),
      ),
    );
  }
});
