"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Schlanke SVG-Diagramme ohne Fremdbibliothek. Kategoriale Farben in fester Reihenfolge
 * (--series-1/2/3, validiert auf Farbfehlsichtigkeit), eine y-Achse, Hover- und
 * Tastatur-Tooltips; alle Werte sind zusätzlich als Tabelle verfügbar.
 */

export interface Series {
  key: string;
  label: string;
  color: string; // CSS-Variable, z. B. "var(--series-1)"
  values: (number | null)[];
}

const H = 180;
const PAD = { top: 12, right: 24, bottom: 22, left: 44 };

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const exp = 10 ** Math.floor(Math.log10(v));
  const n = v / exp;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return step * exp;
}

function Legend({ series, extra }: { series: Series[]; extra?: React.ReactNode }) {
  if (series.length < 2 && !extra) return null;
  return (
    <div className="flex flex-wrap items-center gap-3 text-[11px] text-fg-muted">
      {series.length >= 2 &&
        series.map((s) => (
          <span key={s.key} className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />
            {s.label}
          </span>
        ))}
      {extra}
    </div>
  );
}

function Tooltip({
  x,
  title,
  rows,
  width,
}: {
  x: number;
  title: string;
  rows: { label: string; value: string; color?: string }[];
  width: number;
}) {
  const left = Math.min(Math.max(x, 70), width - 70);
  return (
    <div
      className="pointer-events-none absolute top-0 z-10 -translate-x-1/2 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-[11px] shadow-lg"
      style={{ left }}
      role="status"
    >
      <p className="mb-0.5 text-fg-subtle">{title}</p>
      {rows.map((r) => (
        <p key={r.label} className="flex items-center gap-1.5 whitespace-nowrap">
          {r.color && <span className="h-0.5 w-3 rounded" style={{ background: r.color }} />}
          <span className="font-semibold text-fg tabular-nums">{r.value}</span>
          <span className="text-fg-subtle">{r.label}</span>
        </p>
      ))}
    </div>
  );
}

function useWidth(): [number, React.RefObject<HTMLDivElement | null>] {
  const [width, setWidth] = useState(600);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (w) setWidth(Math.round(w));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [width, ref];
}

/** Gruppierte Säulen je Kategorie (z. B. Kosten und Erlös je Tag). */
export function GroupedBars({
  labels,
  series,
  format,
  axisFormat = format,
  muted,
  ariaLabel,
  extraLegend,
}: {
  labels: string[];
  series: Series[];
  format: (v: number) => string;
  axisFormat?: (v: number) => string;
  muted?: boolean[];
  ariaLabel: string;
  extraLegend?: React.ReactNode;
}) {
  const [width, ref] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const max = niceMax(Math.max(0, ...series.flatMap((s) => s.values.map((v) => v ?? 0))));
  const plotW = Math.max(10, width - PAD.left - PAD.right);
  const plotH = H - PAD.top - PAD.bottom;
  const band = plotW / Math.max(1, labels.length);
  const gap = 2;
  const barW = Math.max(2, Math.min(18, (band * 0.7 - gap * (series.length - 1)) / series.length));
  const groupW = barW * series.length + gap * (series.length - 1);
  const y = (v: number) => PAD.top + plotH - (v / max) * plotH;
  const ticks = [0, 0.5, 1].map((f) => f * max);
  const labelEvery = Math.ceil(labels.length / Math.max(1, Math.floor(plotW / 48)));

  return (
    <figure className="flex flex-col gap-2">
      <div ref={ref} className="relative">
        <svg width={width} height={H} role="img" aria-label={ariaLabel} className="block">
          {ticks.map((t) => (
            <g key={t}>
              <line
                x1={PAD.left}
                x2={width - PAD.right}
                y1={y(t)}
                y2={y(t)}
                stroke="var(--line)"
                strokeWidth={1}
              />
              <text
                x={PAD.left - 6}
                y={y(t) + 3}
                textAnchor="end"
                fontSize={10}
                fill="var(--fg-subtle)"
              >
                {axisFormat(t)}
              </text>
            </g>
          ))}
          {labels.map((label, i) => {
            const x0 = PAD.left + i * band + (band - groupW) / 2;
            return (
              <g
                key={label + i}
                tabIndex={0}
                onPointerEnter={() => setHover(i)}
                onPointerLeave={() => setHover(null)}
                onFocus={() => setHover(i)}
                onBlur={() => setHover(null)}
                className="outline-none"
              >
                <rect
                  x={PAD.left + i * band}
                  y={PAD.top}
                  width={band}
                  height={plotH}
                  fill={hover === i ? "var(--surface-2)" : "transparent"}
                />
                {series.map((s, k) => {
                  const v = s.values[i] ?? 0;
                  const h = Math.max(0, (v / max) * plotH);
                  const r = Math.min(4, barW / 2, h);
                  const x = x0 + k * (barW + gap);
                  const top = PAD.top + plotH - h;
                  return h > 0 ? (
                    <path
                      key={s.key}
                      d={`M${x},${PAD.top + plotH} V${top + r} Q${x},${top} ${x + r},${top} H${x + barW - r} Q${x + barW},${top} ${x + barW},${top + r} V${PAD.top + plotH} Z`}
                      fill={s.color}
                      opacity={muted?.[i] ? 0.45 : 1}
                    />
                  ) : null;
                })}
                {i % labelEvery === 0 && (
                  <text
                    x={PAD.left + i * band + band / 2}
                    y={H - 6}
                    textAnchor="middle"
                    fontSize={10}
                    fill="var(--fg-subtle)"
                  >
                    {label}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
        {hover !== null && (
          <Tooltip
            x={PAD.left + hover * band + band / 2}
            width={width}
            title={`${labels[hover]}${muted?.[hover] ? " (inkl. Prognose)" : ""}`}
            rows={series.map((s) => ({
              label: s.label,
              value: s.values[hover] == null ? "–" : format(s.values[hover]!),
              color: s.color,
            }))}
          />
        )}
      </div>
      <Legend series={series} extra={extraLegend} />
    </figure>
  );
}

/** Linie (eine Reihe) mit optionaler Ziellinie und Fadenkreuz-Tooltip. */
export function LineChart({
  labels,
  series,
  format,
  min = 0,
  maxValue,
  target,
  ariaLabel,
}: {
  labels: string[];
  series: Series;
  format: (v: number) => string;
  min?: number;
  maxValue?: number;
  target?: { value: number; label: string };
  ariaLabel: string;
}) {
  const [width, ref] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const vals = series.values.filter((v): v is number => v != null);
  const max = maxValue ?? niceMax(Math.max(target?.value ?? 0, ...vals, 1));
  const plotW = Math.max(10, width - PAD.left - PAD.right);
  const plotH = H - PAD.top - PAD.bottom;
  const step = labels.length > 1 ? plotW / (labels.length - 1) : 0;
  const x = (i: number) => PAD.left + (labels.length > 1 ? i * step : plotW / 2);
  const y = (v: number) => PAD.top + plotH - ((v - min) / (max - min || 1)) * plotH;
  const segments: string[] = [];
  let cur = "";
  series.values.forEach((v, i) => {
    if (v == null) {
      if (cur) segments.push(cur);
      cur = "";
    } else cur += `${cur ? "L" : "M"}${x(i)},${y(v)} `;
  });
  if (cur) segments.push(cur);
  const ticks = [min, (min + max) / 2, max];
  const labelEvery = Math.ceil(labels.length / Math.max(1, Math.floor(plotW / 48)));
  const pick = (clientX: number, el: SVGSVGElement) => {
    const rect = el.getBoundingClientRect();
    const i = Math.round((clientX - rect.left - PAD.left) / (step || 1));
    setHover(Math.min(labels.length - 1, Math.max(0, i)));
  };

  return (
    <figure className="flex flex-col gap-2">
      <div ref={ref} className="relative">
        <svg
          width={width}
          height={H}
          role="img"
          aria-label={ariaLabel}
          tabIndex={0}
          className="block outline-none"
          onPointerMove={(e) => pick(e.clientX, e.currentTarget)}
          onPointerLeave={() => setHover(null)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight") setHover((h) => Math.min(labels.length - 1, (h ?? -1) + 1));
            if (e.key === "ArrowLeft") setHover((h) => Math.max(0, (h ?? labels.length) - 1));
          }}
          onBlur={() => setHover(null)}
        >
          {ticks.map((t) => (
            <g key={t}>
              <line
                x1={PAD.left}
                x2={width - PAD.right}
                y1={y(t)}
                y2={y(t)}
                stroke="var(--line)"
                strokeWidth={1}
              />
              <text
                x={PAD.left - 6}
                y={y(t) + 3}
                textAnchor="end"
                fontSize={10}
                fill="var(--fg-subtle)"
              >
                {format(t)}
              </text>
            </g>
          ))}
          {target && (
            <g>
              <line
                x1={PAD.left}
                x2={width - PAD.right}
                y1={y(target.value)}
                y2={y(target.value)}
                stroke="var(--fg-subtle)"
                strokeDasharray="4 3"
                strokeWidth={1}
              />
              <text
                x={width - PAD.right}
                y={y(target.value) - 4}
                textAnchor="end"
                fontSize={10}
                fill="var(--fg-muted)"
              >
                {target.label}
              </text>
            </g>
          )}
          {segments.map((d) => (
            <path
              key={d}
              d={d}
              fill="none"
              stroke={series.color}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          ))}
          {series.values.map((v, i) =>
            v != null && (labels.length <= 31 || hover === i) ? (
              <circle
                key={i}
                cx={x(i)}
                cy={y(v)}
                r={hover === i ? 4.5 : 3}
                fill={series.color}
                stroke="var(--surface)"
                strokeWidth={2}
              />
            ) : null,
          )}
          {hover !== null && (
            <line
              x1={x(hover)}
              x2={x(hover)}
              y1={PAD.top}
              y2={PAD.top + plotH}
              stroke="var(--line-strong)"
              strokeWidth={1}
            />
          )}
          {labels.map((l, i) =>
            i % labelEvery === 0 ? (
              <text
                key={l + i}
                x={x(i)}
                y={H - 6}
                textAnchor="middle"
                fontSize={10}
                fill="var(--fg-subtle)"
              >
                {l}
              </text>
            ) : null,
          )}
        </svg>
        {hover !== null && (
          <Tooltip
            x={x(hover)}
            width={width}
            title={labels[hover] ?? ""}
            rows={[
              {
                label: series.label,
                value: series.values[hover] == null ? "keine Daten" : format(series.values[hover]!),
                color: series.color,
              },
            ]}
          />
        )}
      </div>
    </figure>
  );
}

/** Horizontaler Balken in einer Tabellenzelle (Betrag, eine Farbe). */
export function InlineBar({ value, max, label }: { value: number; max: number; label: string }) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  return (
    <span className="flex items-center gap-2">
      <span className="h-2 w-24 shrink-0 overflow-hidden rounded-full bg-surface-2" aria-hidden>
        <span
          className="block h-full rounded-full"
          style={{ width: `${pct}%`, background: "var(--series-1)" }}
        />
      </span>
      <span className="tabular-nums">{label}</span>
    </span>
  );
}
