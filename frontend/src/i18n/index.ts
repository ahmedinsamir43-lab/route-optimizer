import { de, type MessageKey } from "./de";

export type Locale = "de";
const catalogs: Record<Locale, Record<MessageKey, string>> = { de };

/** Aktive Sprache; Umschaltung folgt mit weiteren Katalogen (vorbereitet). */
export const locale: Locale = "de";

export function t(key: MessageKey, vars?: Record<string, string | number>): string {
  let text: string = catalogs[locale][key] ?? key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      text = text.replaceAll(`{${name}}`, String(value));
    }
  }
  return text;
}

/** Status-Beschriftung mit Rückfall auf den Rohwert. */
export function statusLabel(group: "tour" | "live" | "driver" | "order" | "window", value: string) {
  const key = `status.${group}.${value}` as MessageKey;
  return key in catalogs[locale] ? t(key) : value;
}

export type { MessageKey };
