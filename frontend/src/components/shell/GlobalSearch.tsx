"use client";

import { Search, Truck, User, Route, Package } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useMemo, useState } from "react";

import { t } from "@/i18n";
import { useTms } from "@/lib/tms/data";

interface Hit {
  key: string;
  kind: "tour" | "driver" | "vehicle" | "order";
  label: string;
  detail: string;
  tourId: string | null;
}

const ICONS = { tour: Route, driver: User, vehicle: Truck, order: Package };
const KIND_LABEL = { tour: "Tour", driver: "Fahrer", vehicle: "Fahrzeug", order: "Auftrag" };

function norm(s: string) {
  return s.toLocaleLowerCase("de-DE");
}

/** Globale Suche über Touren, Fahrer, Fahrzeuge und eingeplante Aufträge. */
export function GlobalSearch() {
  const { overview } = useTms();
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const listId = useId();

  const index = useMemo<Hit[]>(() => {
    if (!overview) return [];
    const hits: Hit[] = [];
    for (const tour of overview.tours) {
      hits.push({
        key: `t-${tour.id}`,
        kind: "tour",
        label: tour.number,
        detail: `${tour.driver?.name ?? "–"} · ${tour.vehicle?.plate ?? "–"} · ${tour.start.city}`,
        tourId: tour.id,
      });
      for (const stop of tour.stops) {
        if (stop.order_number) {
          hits.push({
            key: `o-${stop.order_number}`,
            kind: "order",
            label: stop.order_number,
            detail: `${stop.customer ?? ""} · ${stop.city} · ${tour.number}`,
            tourId: tour.id,
          });
        }
      }
    }
    for (const d of overview.drivers) {
      hits.push({
        key: `d-${d.id}`,
        kind: "driver",
        label: d.name,
        detail: d.tour_number ? `Tour ${d.tour_number}` : (d.absence_reason ?? "ohne Tour"),
        tourId: d.tour_id,
      });
    }
    for (const v of overview.vehicles) {
      hits.push({
        key: `v-${v.id}`,
        kind: "vehicle",
        label: v.plate,
        detail: `${v.type}${v.tour_id ? "" : " · ohne Tour"}`,
        tourId: v.tour_id,
      });
    }
    return hits;
  }, [overview]);

  const results = useMemo(() => {
    const q = norm(query.trim());
    if (q.length < 2) return [];
    return index.filter((h) => norm(`${h.label} ${h.detail}`).includes(q)).slice(0, 12);
  }, [index, query]);

  const choose = (hit: Hit | undefined) => {
    if (!hit) return;
    setOpen(false);
    setQuery("");
    if (hit.tourId) router.push(`/?tour=${encodeURIComponent(hit.tourId)}`);
  };

  return (
    <div className="relative w-full max-w-md">
      <Search
        className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-fg-subtle"
        aria-hidden
      />
      <input
        type="search"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setOpen(true);
          setActive(0);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((a) => Math.min(a + 1, results.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter") {
            e.preventDefault();
            choose(results[active]);
          }
        }}
        placeholder={t("top.search")}
        aria-label="Globale Suche"
        role="combobox"
        aria-expanded={open && query.length >= 2}
        aria-controls={listId}
        aria-autocomplete="list"
        className="h-9 w-full rounded-xl border border-line bg-surface-2/70 pr-3 pl-9 text-sm text-fg placeholder:text-fg-subtle focus:border-accent focus:ring-2 focus:ring-accent/25 focus:outline-none"
      />
      {open && query.trim().length >= 2 && (
        <ul
          id={listId}
          role="listbox"
          className="absolute top-full right-0 left-0 z-[1100] mt-2 max-h-96 overflow-y-auto rounded-xl border border-line bg-surface py-1 shadow-2xl"
        >
          {results.length === 0 && (
            <li className="px-3 py-2.5 text-sm text-fg-subtle">{t("top.searchEmpty")}</li>
          )}
          {results.map((hit, i) => {
            const Icon = ICONS[hit.kind];
            return (
              <li
                key={hit.key}
                role="option"
                aria-selected={i === active}
                aria-disabled={!hit.tourId}
                onMouseDown={(e) => {
                  e.preventDefault();
                  choose(hit);
                }}
                onMouseEnter={() => setActive(i)}
                className={`flex cursor-pointer items-center gap-3 px-3 py-2 ${
                  i === active ? "bg-surface-2" : ""
                } ${hit.tourId ? "" : "cursor-default opacity-60"}`}
              >
                <Icon className="h-4 w-4 shrink-0 text-fg-subtle" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm text-fg">{hit.label}</p>
                  <p className="truncate text-xs text-fg-subtle">{hit.detail}</p>
                </div>
                <span className="text-[10px] tracking-wide text-fg-subtle uppercase">
                  {KIND_LABEL[hit.kind]}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
