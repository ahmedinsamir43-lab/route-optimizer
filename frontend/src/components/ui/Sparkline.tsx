import { TONE_HEX, type Tone } from "@/lib/tms/status";

/** Kleines Trenddiagramm (Linie mit Fläche); Lücken (null) unterbrechen die Linie. */
export function Sparkline({
  values,
  tone = "accent",
  width = 96,
  height = 28,
  label,
}: {
  values: (number | null)[];
  tone?: Tone;
  width?: number;
  height?: number;
  label?: string;
}) {
  const numbers = values.filter((v): v is number => v !== null && Number.isFinite(v));
  if (numbers.length < 2) {
    return <div style={{ width, height }} aria-hidden />;
  }
  const min = Math.min(...numbers);
  const max = Math.max(...numbers);
  const span = max - min || 1;
  const step = width / Math.max(1, values.length - 1);
  const pad = 2;
  const y = (v: number) => pad + (height - 2 * pad) * (1 - (v - min) / span);
  const segments: string[] = [];
  let current = "";
  values.forEach((v, i) => {
    if (v === null || !Number.isFinite(v)) {
      if (current) segments.push(current);
      current = "";
      return;
    }
    current += `${current ? "L" : "M"}${(i * step).toFixed(1)},${y(v).toFixed(1)}`;
  });
  if (current) segments.push(current);
  const color = TONE_HEX[tone];
  const lastIndex = values.length - 1;
  const last = values[lastIndex];
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className="overflow-visible"
    >
      {segments.map((d) => (
        <path
          key={d}
          d={d}
          fill="none"
          stroke={color}
          strokeWidth={1.5}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      ))}
      {last !== null && last !== undefined && Number.isFinite(last) && (
        <circle cx={lastIndex * step} cy={y(last)} r={2.25} fill={color} />
      )}
    </svg>
  );
}
