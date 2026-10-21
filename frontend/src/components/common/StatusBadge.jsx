import { cx, riskBandStyle, severityStyle } from "../../utils/helpers";

const STYLES = {
  success: "bg-emerald-600 text-white border-emerald-600",
  completed: "bg-emerald-600 text-white border-emerald-600",
  running: "bg-amber-500 text-white border-amber-500",
  queued: "bg-neutral-200 text-neutral-700 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-300 dark:border-neutral-700",
  failed: "bg-red-600 text-white border-red-600",
  error: "bg-red-600 text-white border-red-600",
  "never-run": "bg-neutral-200 text-neutral-500 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-400 dark:border-neutral-700",
  healed: "bg-emerald-600 text-white border-emerald-600",
  refused: "bg-amber-500 text-white border-amber-500",
  open: "bg-red-600 text-white border-red-600",
  reviewing: "bg-amber-500 text-white border-amber-500",
  resolved: "bg-emerald-600 text-white border-emerald-600",
  dismissed: "bg-neutral-200 text-neutral-600 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-300 dark:border-neutral-700",
  online: "bg-emerald-600 text-white border-emerald-600",
  offline: "bg-neutral-200 text-neutral-500 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-400 dark:border-neutral-700",
};

export default function StatusBadge({ value, kind = "status", className }) {
  const normalized = String(value ?? "info").toLowerCase();
  const style =
    STYLES[normalized] ||
    (kind === "risk" ? riskBandStyle(normalized) : null) ||
    (kind === "severity" ? severityStyle(normalized) : null) ||
    STYLES.queued;

  return (
    <span
      className={cx(
        "inline-flex items-center gap-1.5 border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide",
        style,
        className
      )}
    >
      <span
        className={cx(
          "h-1.5 w-1.5 rounded-full",
          ["queued", "never-run", "dismissed", "offline"].includes(normalized)
            ? "bg-current opacity-60"
            : "bg-white dark:bg-neutral-900"
        )}
      />
      {value ?? "info"}
    </span>
  );
}
