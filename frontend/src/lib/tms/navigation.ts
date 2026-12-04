/**
 * Übergabe an eine Navigations-App (Abbiegehinweise, Verkehrslage).
 *
 * Es wird keine Routing-API des TMS abgefragt: Die URL öffnet Google Maps (App, falls
 * installiert, sonst Browser) bzw. über ``geo:`` die vom Fahrer gewählte Navi-App.
 * Dadurch entstehen dem TMS keine API-Kosten. Format der URL: Google „Maps URLs“
 * (https://developers.google.com/maps/documentation/urls/get-started).
 */

interface Point {
  lat: number;
  lng: number;
  name?: string;
}

const coord = (p: Point) => `${p.lat.toFixed(6)},${p.lng.toFixed(6)}`;

/** Navigation zu einem Ziel (startet direkt die Zielführung). */
export function navigationUrl(target: Point): string {
  const q = new URLSearchParams({
    api: "1",
    destination: coord(target),
    travelmode: "driving",
    dir_action: "navigate",
  });
  return `https://www.google.com/maps/dir/?${q}`;
}

/** Restliche Route mit Zwischenzielen (Google Maps: höchstens 9 Zwischenziele). */
export function routeUrl(points: Point[]): string | null {
  const route = points.slice(0, 10);
  if (route.length === 0) return null;
  const destination = route[route.length - 1];
  const q = new URLSearchParams({
    api: "1",
    destination: coord(destination),
    travelmode: "driving",
  });
  const waypoints = route.slice(0, -1).map(coord).join("|");
  if (waypoints) q.set("waypoints", waypoints);
  return `https://www.google.com/maps/dir/?${q}`;
}

/** Android: Auswahl der installierten Navi-App (geo-URI, RFC 5870). */
export function geoUrl(target: Point): string {
  const label = target.name ? `(${encodeURIComponent(target.name)})` : "";
  return `geo:${coord(target)}?q=${coord(target)}${label}`;
}

export function isAndroid(): boolean {
  return typeof navigator !== "undefined" && /Android/i.test(navigator.userAgent);
}
