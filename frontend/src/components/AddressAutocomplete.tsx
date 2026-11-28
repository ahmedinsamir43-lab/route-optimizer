"use client";

import { useMapsLibrary } from "@vis.gl/react-google-maps";
import { useCallback, useEffect, useId, useRef, useState } from "react";

interface Suggestion {
  placeId: string;
  text: string;
  main: string;
  secondary: string;
  prediction: google.maps.places.PlacePrediction;
}

interface Props {
  value: string;
  placeholder?: string;
  ariaLabel: string;
  onChange: (address: string, placeId?: string) => void;
}

const DEBOUNCE_MS = 250;

/**
 * Adressfeld mit Autovervollständigung über die Places API (New)
 * (AutocompleteSuggestion.fetchAutocompleteSuggestions). Ohne geladene Places-Bibliothek
 * funktioniert es als einfaches Textfeld.
 */
export function AddressAutocomplete({ value, placeholder, ariaLabel, onChange }: Props) {
  const places = useMapsLibrary("places");
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const tokenRef = useRef<google.maps.places.AutocompleteSessionToken | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const requestRef = useRef(0);
  const listId = useId();

  useEffect(
    () => () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    },
    [],
  );

  const fetchSuggestions = useCallback(
    (input: string) => {
      if (timerRef.current) clearTimeout(timerRef.current);
      if (!places || input.trim().length < 3) {
        setSuggestions([]);
        return;
      }
      timerRef.current = setTimeout(async () => {
        const requestId = ++requestRef.current;
        tokenRef.current ??= new places.AutocompleteSessionToken();
        try {
          const { suggestions: result } =
            await places.AutocompleteSuggestion.fetchAutocompleteSuggestions({
              input,
              sessionToken: tokenRef.current,
              language: "de",
              region: "de",
            });
          if (requestId !== requestRef.current) return; // veraltete Antwort
          setSuggestions(
            result
              .map((s) => s.placePrediction)
              .filter((p): p is google.maps.places.PlacePrediction => p !== null)
              .map((p) => ({
                placeId: p.placeId,
                text: p.text.toString(),
                main: p.mainText?.toString() ?? p.text.toString(),
                secondary: p.secondaryText?.toString() ?? "",
                prediction: p,
              })),
          );
          setActive(-1);
          setOpen(true);
        } catch {
          setSuggestions([]);
        }
      }, DEBOUNCE_MS);
    },
    [places],
  );

  const select = useCallback(
    async (s: Suggestion) => {
      setOpen(false);
      setSuggestions([]);
      onChange(s.text, s.placeId);
      // Der Abruf von Place-Details schließt die Autocomplete-Sitzung ab (Abrechnung je
      // Sitzung) und liefert die normierte Anschrift.
      try {
        const place = s.prediction.toPlace();
        await place.fetchFields({ fields: ["formattedAddress"] });
        if (place.formattedAddress) onChange(place.formattedAddress, s.placeId);
      } catch {
        /* Anzeige-Text bleibt erhalten */
      } finally {
        tokenRef.current = null;
      }
    },
    [onChange],
  );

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
      if (s) void select(s);
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  const expanded = open && suggestions.length > 0;

  return (
    <div className="relative min-w-0 flex-1">
      <input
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
          fetchSuggestions(e.target.value);
        }}
        onKeyDown={onKeyDown}
        onFocus={() => suggestions.length > 0 && setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-200 focus:outline-none"
      />
      {expanded && (
        <ul
          id={listId}
          role="listbox"
          className="absolute z-30 mt-1 max-h-64 w-full overflow-auto rounded-md border border-slate-200 bg-white py-1 text-sm shadow-lg"
        >
          {suggestions.map((s, i) => (
            <li
              key={s.placeId}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault();
                void select(s);
              }}
              className={`cursor-pointer px-3 py-1.5 ${i === active ? "bg-blue-50" : "hover:bg-slate-50"}`}
            >
              <span className="font-medium text-slate-900">{s.main}</span>
              {s.secondary && <span className="ml-1 text-slate-500">{s.secondary}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
