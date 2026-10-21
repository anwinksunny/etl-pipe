import { cx, trustBar } from "../../utils/helpers";

export default function Meter({ label, value, suffix = "%", tone, max = 100 }) {
  const numeric = Number(value) || 0;
  const width = Math.max(0, Math.min(100, (numeric / max) * 100));
  const bar = tone || trustBar(numeric);

  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="text-sm font-medium text-neutral-700 dark:text-neutral-300">
          {label}
        </span>
        <span className="font-mono text-sm font-semibold text-neutral-900 dark:text-neutral-100">
          {numeric}
          {suffix}
        </span>
      </div>
      <div className="mt-1 h-1.5 w-full bg-neutral-200 dark:bg-neutral-800">
        <div className={cx("h-full transition-all duration-500", bar)} style={{ width: `${width}%` }} />
      </div>
    </div>
  );
}
