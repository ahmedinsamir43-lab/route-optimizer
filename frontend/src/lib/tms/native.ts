/**
 * Anbindung an die Android-App (Capacitor). Im Browser sind alle Funktionen inaktiv.
 *
 * Hintergrund-GPS über das Plugin `@capacitor-community/background-geolocation`
 * (MIT-Lizenz): Ein Android-Vordergrunddienst mit dauerhafter Benachrichtigung liefert
 * Positionen auch bei gesperrtem Bildschirm. Das Plugin ist nur in der App eingebunden;
 * die Webseite spricht es über die Capacitor-Brücke an.
 */
import { Capacitor, registerPlugin } from "@capacitor/core";
import { useSyncExternalStore } from "react";

export interface NativeLocation {
  latitude: number;
  longitude: number;
  accuracy: number;
  time: number | null;
}

interface NativeLocationError {
  message: string;
  code?: string;
}

interface BackgroundGeolocationPlugin {
  addWatcher(
    options: {
      backgroundMessage?: string;
      backgroundTitle?: string;
      requestPermissions?: boolean;
      stale?: boolean;
      distanceFilter?: number;
    },
    callback: (location?: NativeLocation, error?: NativeLocationError) => void,
  ): Promise<string>;
  removeWatcher(options: { id: string }): Promise<void>;
  openSettings(): Promise<void>;
}

export const BackgroundGeolocation =
  registerPlugin<BackgroundGeolocationPlugin>("BackgroundGeolocation");

export function isNativeApp(): boolean {
  try {
    return Capacitor.isNativePlatform() && Capacitor.isPluginAvailable("BackgroundGeolocation");
  } catch {
    return false;
  }
}

const noop = () => () => {};

/** true, wenn die Seite in der Android-App mit Hintergrund-GPS läuft (Server: false). */
export function useNativeApp(): boolean {
  return useSyncExternalStore(noop, isNativeApp, () => false);
}
