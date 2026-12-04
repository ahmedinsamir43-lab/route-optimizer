"use client";

import { Bell } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Popover } from "@/components/ui/Overlay";
import { Pill } from "@/components/ui/Pill";
import { Segmented } from "@/components/ui/Segmented";
import { t } from "@/i18n";
import { useTms } from "@/lib/tms/data";
import { severityTone } from "@/lib/tms/status";
import type { Notification, Severity } from "@/lib/tms/types";
import { fmt } from "@/lib/tms/format";

const SEVERITY_LABEL: Record<Severity, string> = {
  critical: "Kritisch",
  warning: "Warnung",
  info: "Information",
};

export function NotificationList({
  items,
  onOpen,
  compact = false,
}: {
  items: Notification[];
  onOpen: (n: Notification) => void;
  compact?: boolean;
}) {
  if (items.length === 0) {
    return (
      <p className="px-4 py-6 text-center text-sm text-fg-subtle">{t("top.noNotifications")}</p>
    );
  }
  return (
    <ul className="divide-y divide-line">
      {items.map((n) => (
        <li key={n.id}>
          <button
            type="button"
            onClick={() => onOpen(n)}
            disabled={!n.tour_id}
            className="flex w-full gap-3 px-4 py-3 text-left transition enabled:hover:bg-surface-2 disabled:cursor-default"
          >
            <span
              className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                n.severity === "critical"
                  ? "bg-bad"
                  : n.severity === "warning"
                    ? "bg-warn"
                    : "bg-accent"
              }`}
              aria-hidden
            />
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-2">
                <span className="truncate text-[13px] font-medium text-fg">{n.title}</span>
                <span className="ml-auto shrink-0 text-[11px] text-fg-subtle tabular-nums">
                  {fmt.clock(n.at)}
                </span>
              </span>
              <span
                className={`mt-0.5 block text-xs text-fg-muted ${compact ? "line-clamp-2" : ""}`}
              >
                {n.message}
              </span>
              {!compact && n.recommendations.length > 0 && (
                <span className="mt-1.5 flex flex-wrap gap-1">
                  {n.recommendations.map((r) => (
                    <span
                      key={r.action}
                      title={r.reason}
                      className="rounded-md bg-surface-3 px-1.5 py-0.5 text-[10px] text-fg-muted"
                    >
                      {r.label}
                    </span>
                  ))}
                </span>
              )}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

export function NotificationCenter() {
  const { overview } = useTms();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<"all" | Severity>("all");
  const items = overview?.notifications ?? [];
  const relevant = items.filter((n) => n.severity !== "info").length;
  const critical = items.filter((n) => n.severity === "critical").length;
  const shown = filter === "all" ? items : items.filter((n) => n.severity === filter);

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={`${t("top.notifications")} (${relevant} offen)`}
        aria-expanded={open}
        className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-line text-fg-muted transition hover:bg-surface-2 hover:text-fg"
      >
        <Bell className="h-4 w-4" aria-hidden />
        {relevant > 0 && (
          <span
            className={`absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-semibold text-white ${
              critical ? "bg-bad" : "bg-warn"
            }`}
          >
            {relevant}
          </span>
        )}
      </button>
      <Popover open={open} onClose={() => setOpen(false)} className="w-[min(92vw,26rem)]">
        <div className="flex items-center gap-2 border-b border-line px-4 py-3">
          <p className="text-sm font-semibold text-fg">{t("top.notifications")}</p>
          {overview?.meta.simulated && (
            <Pill tone="violet" dot={false}>
              simuliert
            </Pill>
          )}
          <div className="ml-auto">
            <Segmented
              size="xs"
              label="Schweregrad filtern"
              value={filter}
              onChange={setFilter}
              options={[
                { value: "all", label: "Alle" },
                { value: "critical", label: SEVERITY_LABEL.critical },
                { value: "warning", label: SEVERITY_LABEL.warning },
                { value: "info", label: "Info" },
              ]}
            />
          </div>
        </div>
        <div className="max-h-[60vh] overflow-y-auto">
          <NotificationList
            items={shown}
            onOpen={(n) => {
              setOpen(false);
              if (n.tour_id) router.push(`/?tour=${encodeURIComponent(n.tour_id)}`);
            }}
          />
        </div>
      </Popover>
    </div>
  );
}

export { SEVERITY_LABEL, severityTone };
