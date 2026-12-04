import { TONE_CLASSES, type Tone } from "@/lib/tms/status";

export function Pill({
  tone,
  children,
  dot = true,
  className = "",
  title,
}: {
  tone: Tone;
  children: React.ReactNode;
  dot?: boolean;
  className?: string;
  title?: string;
}) {
  const c = TONE_CLASSES[tone];
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${c.bg} ${c.text} ${className}`}
    >
      {dot && <span className={`h-1.5 w-1.5 rounded-full ${c.dot}`} aria-hidden />}
      {children}
    </span>
  );
}

/** Kennzeichnung simulierter Daten (Demo-Modus). */
export function SimulatedBadge({ className = "" }: { className?: string }) {
  return (
    <span
      title="Simulierte Demodaten – keine realen Fahrzeuge, Personen oder Unternehmen"
      className={`inline-flex items-center rounded-md border border-violet/40 bg-violet-soft px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-violet-text uppercase ${className}`}
    >
      Demo
    </span>
  );
}

export function PhaseBadge({ phase }: { phase: number }) {
  return (
    <span
      title={`Nicht Teil der aktuellen Ausbaustufe (ursprünglich Phase ${phase})`}
      className="rounded-md border border-line-strong px-1.5 py-px text-[10px] font-medium text-fg-subtle"
    >
      geplant
    </span>
  );
}
