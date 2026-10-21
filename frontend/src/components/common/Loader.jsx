export default function Loader({ label = "Loading" }) {
  return (
    <div
      className="flex flex-col items-center justify-center gap-3 py-14 text-neutral-500 dark:text-neutral-400"
      role="status"
      aria-live="polite"
    >
      <span className="h-9 w-9 animate-spin rounded-full border-[3px] border-neutral-300 border-t-neutral-900 dark:border-neutral-700 dark:border-t-neutral-100" />
      <p className="text-sm font-medium">{label}…</p>
      <span className="flex items-center gap-1.5" aria-hidden="true">
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-neutral-400 dark:bg-neutral-500" />
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-neutral-400 [animation-delay:150ms] dark:bg-neutral-500" />
        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-neutral-400 [animation-delay:300ms] dark:bg-neutral-500" />
      </span>
    </div>
  );
}

export function RefreshIndicator({ label = "Updating" }) {
  return (
    <span
      className="inline-flex items-center gap-2 text-xs font-medium text-neutral-500 dark:text-neutral-400"
      role="status"
      aria-live="polite"
    >
      <span className="h-2 w-2 animate-pulse-ring rounded-full bg-emerald-500" />
      {label}…
    </span>
  );
}
