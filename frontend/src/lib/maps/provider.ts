/**
 * Abstraktion der Karten- und Routinganbieter.
 *
 * Die Flottenkarte des TMS nutzt eine Kachelkarte (Raster) und zeichnet Routen selbst;
 * Routing-Geometrien liefert das Backend. Anbieter unterscheiden sich daher nur in
 * Kachelquelle, Attribution und Nutzungsbedingungen. Google Maps bleibt dem
 * Routenoptimierer vorbehalten (eigene Komponente, @vis.gl/react-google-maps), weil die
 * Google-Nutzungsbedingungen die Darstellung von Google-Daten auf Fremdkarten einschränken.
 */
export type MapProviderId = "osm" | "mapbox" | "google";

export interface TileProvider {
  id: MapProviderId;
  label: string;
  tileUrl: string;
  attribution: string;
  maxZoom: number;
  /** Nutzungshinweis (z. B. Tile Usage Policy) */
  policy: string;
  available: boolean;
}

export const TILE_PROVIDERS: Record<MapProviderId, TileProvider> = {
  osm: {
    id: "osm",
    label: "OpenStreetMap",
    tileUrl: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
    maxZoom: 19,
    policy:
      "OSM-Kacheln sind für geringe Last vorgesehen (Tile Usage Policy); im Produktivbetrieb eigenen oder kommerziellen Kachelserver verwenden.",
    available: true,
  },
  mapbox: {
    id: "mapbox",
    label: "Mapbox (vorbereitet)",
    tileUrl:
      "https://api.mapbox.com/styles/v1/mapbox/dark-v11/tiles/{z}/{x}/{y}?access_token={token}",
    attribution: "&copy; Mapbox &copy; OpenStreetMap",
    maxZoom: 20,
    policy: "Kostenpflichtig ab Freikontingent; Zugriffstoken erforderlich.",
    available: false,
  },
  google: {
    id: "google",
    label: "Google Maps (nur Routenoptimierer)",
    tileUrl: "",
    attribution: "&copy; Google",
    maxZoom: 21,
    policy: "Nur über die Maps JavaScript API; Darstellung im Routenoptimierer.",
    available: false,
  },
};

export function getTileProvider(id: MapProviderId = "osm"): TileProvider {
  const provider = TILE_PROVIDERS[id];
  return provider.available ? provider : TILE_PROVIDERS.osm;
}
