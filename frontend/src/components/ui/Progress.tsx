import { TONE_CLASSES, type Tone } from "@/lib/tms/status";

export function Progress({
  value,
  tone = "accent",
  label,
  className = "",
}: {
  value: number;
  tone?: Tone;
  label: string;
  className?: string;
}) {
  const pct = Math.max(0, Math.min(100, value));
  return (
    <div
      className={`h-1.5 overflow-hidden rounded-full bg-surface-3 ${className}`}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
    >
      <div
        className={`h-full rounded-full transition-[width] duration-700 ${TONE_CLASSES[tone].dot}`}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
