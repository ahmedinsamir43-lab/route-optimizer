"use client";

import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useState } from "react";

import type { StopInput } from "@/lib/types";
import { AddressAutocomplete } from "./AddressAutocomplete";

interface Props {
  stops: StopInput[];
  roundTrip: boolean;
  onChange: (stops: StopInput[]) => void;
  onRemove: (id: string) => void;
}

export function roleOf(index: number, count: number, roundTrip: boolean) {
  if (index === 0) return "start" as const;
  if (!roundTrip && index === count - 1) return "end" as const;
  return "stop" as const;
}

function StopRow({
  stop,
  index,
  count,
  roundTrip,
  canRemove,
  onUpdate,
  onRemove,
}: {
  stop: StopInput;
  index: number;
  count: number;
  roundTrip: boolean;
  canRemove: boolean;
  onUpdate: (patch: Partial<StopInput>) => void;
  onRemove: () => void;
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id: stop.id });
  const role = roleOf(index, count, roundTrip);
  const badge =
    role === "start"
      ? { text: "S", cls: "bg-emerald-600", title: "Start" }
      : role === "end"
        ? { text: "Z", cls: "bg-rose-600", title: "Ziel" }
        : { text: String(index), cls: "bg-slate-500", title: `Zwischenstopp ${index}` };
  const hasWindow = Boolean(stop.windowStart || stop.windowEnd);
  const [windowOpen, setWindowOpen] = useState(hasWindow);
  const windowLabel = hasWindow
    ? `Zeitfenster ${stop.windowStart || "…"}–${stop.windowEnd || "…"}`
    : "Zeitfenster festlegen";

  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`flex flex-col gap-2 rounded-lg border bg-surface p-2 ${
        isDragging ? "z-20 border-accent shadow-lg" : "border-line"
      }`}
    >
      <div className="flex items-center gap-2">
        <button
          type="button"
          ref={setActivatorNodeRef}
          {...attributes}
          {...listeners}
          aria-label={`${badge.title} verschieben`}
          className="cursor-grab touch-none rounded px-1 text-fg-subtle hover:bg-surface-2 hover:text-fg-muted active:cursor-grabbing"
        >
          <svg width="12" height="18" viewBox="0 0 12 18" fill="currentColor" aria-hidden>
            {[3, 9, 15].map((y) => (
              <g key={y}>
                <circle cx="3" cy={y} r="1.5" />
                <circle cx="9" cy={y} r="1.5" />
              </g>
            ))}
          </svg>
        </button>
        <span
          title={badge.title}
          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold text-white ${badge.cls}`}
        >
          {badge.text}
        </span>
        <AddressAutocomplete
          value={stop.address}
          ariaLabel={`Adresse ${badge.title}`}
          placeholder={
            role === "start" ? "Startadresse" : role === "end" ? "Zieladresse" : "Adresse"
          }
          onChange={(address, placeId) => onUpdate({ address, placeId })}
        />
        <label
          className="flex shrink-0 items-center gap-1 text-xs text-fg-subtle"
          title="Aufenthaltsdauer"
        >
          <input
            type="number"
            min={0}
            max={1440}
            step={1}
            inputMode="numeric"
            aria-label={`Aufenthaltsdauer ${badge.title} in Minuten`}
            value={Number.isFinite(stop.serviceMinutes) ? stop.serviceMinutes : ""}
            onChange={(e) => onUpdate({ serviceMinutes: Math.max(0, e.target.valueAsNumber || 0) })}
            className="w-14 rounded-md border border-line-strong px-1.5 py-1.5 text-right text-sm text-fg focus:border-accent focus:ring-2 focus:ring-accent/30 focus:outline-none"
          />
          min
        </label>
        <button
          type="button"
          onClick={() => setWindowOpen((open) => !open)}
          aria-expanded={windowOpen}
          aria-label={`${windowLabel} (${badge.title})`}
          title={windowLabel}
          className={`rounded p-1 hover:bg-surface-2 ${
            hasWindow ? "text-accent-text" : "text-fg-subtle hover:text-fg-muted"
          }`}
        >
          <svg
            width="16"
            height="16"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            aria-hidden
          >
            <circle cx="8" cy="8" r="6.2" />
            <path d="M8 4.6V8l2.3 1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
        <button
          type="button"
          onClick={onRemove}
          disabled={!canRemove}
          aria-label={`${badge.title} entfernen`}
          className="rounded p-1 text-fg-subtle hover:bg-bad-soft hover:text-bad disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent"
        >
          <svg
            width="16"
            height="16"
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            aria-hidden
          >
            <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
          </svg>
        </button>
      </div>
      {windowOpen && (
        <div className="flex flex-wrap items-center gap-2 pl-12 text-xs text-fg-muted">
          <span title="Hartes Zeitfenster: Bedienbeginn muss in diesem Zeitraum liegen; bei früher Ankunft wird gewartet.">
            Zeitfenster
          </span>
          <input
            type="time"
            value={stop.windowStart ?? ""}
            aria-label={`Zeitfenster Beginn ${badge.title}`}
            onChange={(e) => onUpdate({ windowStart: e.target.value || undefined })}
            className="rounded-md border border-line-strong bg-surface px-1.5 py-1 text-sm text-fg focus:border-accent focus:ring-2 focus:ring-accent/30 focus:outline-none"
          />
          <span>bis</span>
          <input
            type="time"
            value={stop.windowEnd ?? ""}
            aria-label={`Zeitfenster Ende ${badge.title}`}
            onChange={(e) => onUpdate({ windowEnd: e.target.value || undefined })}
            className="rounded-md border border-line-strong bg-surface px-1.5 py-1 text-sm text-fg focus:border-accent focus:ring-2 focus:ring-accent/30 focus:outline-none"
          />
          {hasWindow && (
            <button
              type="button"
              onClick={() => onUpdate({ windowStart: undefined, windowEnd: undefined })}
              className="rounded px-1.5 py-0.5 text-fg-subtle hover:bg-surface-2 hover:text-fg"
            >
              entfernen
            </button>
          )}
          {stop.windowStart && stop.windowEnd && stop.windowStart >= stop.windowEnd && (
            <span className="text-bad">Beginn muss vor dem Ende liegen</span>
          )}
        </div>
      )}
    </li>
  );
}

/** Sortierbare Stoppliste: Position 1 = Start, letzte Position = Ziel (außer bei Rundtour). */
export function StopList({ stops, roundTrip, onChange, onRemove }: Props) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const minStops = 2;

  const onDragEnd = ({ active, over }: DragEndEvent) => {
    if (!over || active.id === over.id) return;
    const from = stops.findIndex((s) => s.id === active.id);
    const to = stops.findIndex((s) => s.id === over.id);
    onChange(arrayMove(stops, from, to));
  };

  return (
    <DndContext
      id="stop-list"
      sensors={sensors}
      collisionDetection={closestCenter}
      onDragEnd={onDragEnd}
    >
      <SortableContext items={stops.map((s) => s.id)} strategy={verticalListSortingStrategy}>
        <ol className="flex flex-col gap-2">
          {stops.map((stop, index) => (
            <StopRow
              key={stop.id}
              stop={stop}
              index={index}
              count={stops.length}
              roundTrip={roundTrip}
              canRemove={stops.length > minStops}
              onUpdate={(patch) =>
                onChange(stops.map((s) => (s.id === stop.id ? { ...s, ...patch } : s)))
              }
              onRemove={() => onRemove(stop.id)}
            />
          ))}
        </ol>
      </SortableContext>
    </DndContext>
  );
}
