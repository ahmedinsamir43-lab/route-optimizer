import { AlertTriangle, Inbox, RefreshCw } from "lucide-react";

export function Skeleton({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded-lg bg-surface-3/70 ${className}`} aria-hidden />;
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-1.5 px-4 py-8 text-center">
      <Inbox className="h-5 w-5 text-fg-subtle" aria-hidden />
      <p className="text-sm font-medium text-fg-muted">{title}</p>
      {hint && <p className="max-w-sm text-xs text-fg-subtle">{hint}</p>}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      role="alert"
      className="flex flex-col items-center justify-center gap-2 px-4 py-8 text-center"
    >
      <AlertTriangle className="h-5 w-5 text-bad-text" aria-hidden />
      <p className="max-w-md text-sm text-fg-muted">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 rounded-lg border border-line-strong px-3 py-1.5 text-xs font-medium text-fg hover:bg-surface-2"
        >
          <RefreshCw className="h-3.5 w-3.5" aria-hidden /> Erneut versuchen
        </button>
      )}
    </div>
  );
}
