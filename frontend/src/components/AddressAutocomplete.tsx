"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { useAccessPassword } from "@/lib/access";
import { fetchSuggestions, type AddressSuggestion } from "@/lib/api";

interface Props {
  value: string;
  placeholder?: string;
  ariaLabel: string;
  onChange: (address: string, placeId?: string) => void;
}

const DEBOUNCE_MS = 400;
const MIN_CHARS = 4;

function newSessionToken(): string {
  try {
    return crypto.randomUUID();
  } catch {
    return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  }
}

/**
 * Adressfeld mit Vorschlägen. Die Anfragen laufen über das Backend (Places API New),
 * damit jede Anfrage gegen das monatliche Freikontingent gezählt wird. Wartezeit und
 * Mindestlänge halten die Zahl der Anfragen niedrig. Ohne Vorschläge funktioniert das
 * Feld als einfaches Textfeld.
 */
export function AddressAutocomplete({ value, placeholder, ariaLabel, onChange }: Props) {
  const password = useAccessPassword();
  const [suggestions, setSuggestions] = useState<AddressSuggestion[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [hint, setHint] = useState<string | null>(null);
  const tokenRef = useRef<string | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const lastQueryRef = useRef("");
  const inputRef = useRef<HTMLInputElement>(null);
  const listId = useId();

  useEffect(
    () => () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      abortRef.current?.abort();
    },
    [],
  );

  const requestSuggestions = useCallback(
    (input: string) => {
      if (timerRef.current) clearTimeout(timerRef.current);
      const query = input.trim();
      if (query.length < MIN_CHARS) {
        setSuggestions([]);
        lastQueryRef.current = "";
        return;
      }
      timerRef.current = setTimeout(async () => {
        if (query === lastQueryRef.current) return; // keine doppelte Anfrage
        lastQueryRef.current = query;
        abortRef.current?.abort();
        const controller = new AbortController();
        abortRef.current = controller;
        tokenRef.current ??= newSessionToken();
        try {
          const result = await fetchSuggestions(
            query,
            tokenRef.current,
            password,
            controller.signal,
          );
          setSuggestions(result);
          setHint(null);
          setActive(-1);
          // Nur öffnen, wenn das Feld noch bearbeitet wird (verspätete Antworten ignorieren)
          setOpen(document.activeElement === inputRef.current);
        } catch (err) {
          if (controller.signal.aborted) return;
          lastQueryRef.current = ""; // fehlgeschlagene Anfrage später erneut zulassen
          setSuggestions([]);
          const message = err instanceof Error ? err.message : "";
          setHint(
            /Passwort/i.test(message)
              ? "Für Adressvorschläge zuerst das Zugangspasswort eingeben."
              : /Freikontingent/i.test(message)
                ? "Monatliches Kontingent für Vorschläge ausgeschöpft – Adresse bitte ausschreiben."
                : null,
          );
        }
      }, DEBOUNCE_MS);
    },
    [password],
  );

  const select = (s: AddressSuggestion) => {
    setOpen(false);
    setSuggestions([]);
    tokenRef.current = null; // Sitzung endet mit der Auswahl
    lastQueryRef.current = s.text;
    onChange(s.text, s.place_id);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open || suggestions.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => (a + 1) % suggestions.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => (a <= 0 ? suggestions.length - 1 : a - 1));
    } else if (e.key === "Enter" && active >= 0) {
      e.preventDefault();
      const s = suggestions[active];
      if (s) select(s);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  const expanded = open && suggestions.length > 0;

  return (
    <div className="relative min-w-0 flex-1">
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-label={ariaLabel}
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={value}
        placeholder={placeholder}
        onChange={(e) => {
          onChange(e.target.value, undefined);
          requestSuggestions(e.target.value);
        }}
        onKeyDown={onKeyDown}
        onFocus={() => suggestions.length > 0 && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        className="w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-fg placeholder:text-fg-subtle focus:border-accent focus:ring-2 focus:ring-accent/30 focus:outline-none"
      />
      {hint && !expanded && <p className="mt-1 text-[11px] text-fg-subtle">{hint}</p>}
      {expanded && (
        <ul
          id={listId}
          role="listbox"
          className="absolute z-30 mt-1 max-h-64 w-full overflow-auto rounded-md border border-line bg-surface py-1 text-sm shadow-lg"
        >
          {suggestions.map((s, i) => (
            <li
              key={s.place_id}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault();
                select(s);
              }}
              className={`cursor-pointer px-3 py-1.5 ${i === active ? "bg-accent-soft" : "hover:bg-surface-2"}`}
            >
              <span className="font-medium text-fg">{s.main}</span>
              {s.secondary && <span className="ml-1 text-fg-subtle">{s.secondary}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
