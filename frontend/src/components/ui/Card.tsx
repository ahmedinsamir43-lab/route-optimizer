import type { LucideIcon } from "lucide-react";

export function Card({
  title,
  icon: Icon,
  actions,
  subtitle,
  children,
  className = "",
  bodyClassName = "p-4",
  id,
}: {
  title?: React.ReactNode;
  icon?: LucideIcon;
  actions?: React.ReactNode;
  subtitle?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
  id?: string;
}) {
  return (
    <section
      id={id}
      className={`flex min-w-0 flex-col rounded-2xl border border-line bg-surface shadow-card ${className}`}
    >
      {(title || actions) && (
        <header className="flex min-h-12 items-center gap-2 border-b border-line px-4 py-2.5">
          {Icon && <Icon className="h-4 w-4 shrink-0 text-fg-subtle" aria-hidden />}
          <div className="min-w-0">
            {title && <h2 className="truncate text-sm font-semibold text-fg">{title}</h2>}
            {subtitle && <p className="truncate text-xs text-fg-subtle">{subtitle}</p>}
          </div>
          {actions && <div className="ml-auto flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={`min-h-0 flex-1 ${bodyClassName}`}>{children}</div>
    </section>
  );
}
