import { cx } from "../../utils/helpers";

const ACCENTS = {
  danger: "bg-red-600",
  warning: "bg-amber-500",
  success: "bg-emerald-600",
  neutral: "bg-neutral-400",
};

export default function MetricCard({ title, value, sub, accent = "neutral", className = "", loading = false }) {
  return (
    <div
      className={cx("card relative overflow-hidden p-5", className)}
      aria-busy={loading}
    >
      <span className={cx("absolute inset-y-0 left-0 w-1", ACCENTS[accent] || ACCENTS.neutral)} />
      <div className="pl-2">
        <p className="text-sm font-semibold text-neutral-700 dark:text-neutral-300">{title}</p>
        {loading ? (
          <div className="mt-2 space-y-2" role="status" aria-label={`Loading ${title}`}>
            <span className="block h-9 w-28 animate-pulse bg-neutral-200 dark:bg-neutral-800" />
            <span className="block h-4 w-36 animate-pulse bg-neutral-100 dark:bg-neutral-800/70" />
          </div>
        ) : (
          <>
            <p className="mt-2 font-mono text-3xl font-bold text-neutral-900 dark:text-neutral-100">{value}</p>
            {sub && <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-400">{sub}</p>}
          </>
        )}
      </div>
    </div>
  );
}
