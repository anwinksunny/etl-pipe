import { cx, formatDuration, formatNumber } from "../../utils/helpers";
import { STAGE_LABELS } from "../../utils/constants";
import Loader, { RefreshIndicator } from "../common/Loader";

/**
 * The ETL processing pipeline, rendered as an ordered chain of stages.
 *
 * Two jobs in one component:
 *
 * * **overview** — pass `stages` from `GET /api/pipeline/stages` and each stage
 *   shows the seconds it took in the latest run (`—` when it did not run);
 * * **live** — pass `currentStage` from the running job and the active stage is
 *   highlighted as it streams over the WebSocket.
 */
export default function StageFlow({
  stages = [],
  currentStage = null,
  progress = 0,
  running = false,
  totalSeconds = null,
  title = "Processing pipeline",
  showDescriptions = true,
  className = "",
  loading = false,
  refreshing = false,
}) {
  if (loading) {
    return (
      <div className={cx("card cuboid p-5", className)}>
        <h2 className="section-title">{title}</h2>
        <Loader label="Loading pipeline stages" />
      </div>
    );
  }

  if (!stages.length) {
    return (
      <div className={cx("card cuboid p-5", className)}>
        <h2 className="section-title">{title}</h2>
        <p className="mt-3 text-sm text-neutral-500 dark:text-neutral-400">
          No stage catalogue available — is the backend running?
        </p>
      </div>
    );
  }

  const activeIndex = running ? stages.findIndex((stage) => stage.key === currentStage) : -1;
  const activeProgress = Math.max(0, Math.min(100, Number(progress) || 0));
  // While a job is live the status comes from the streamed stage alone; once it
  // has finished the measured timings decide which stages actually ran.
  const isDone = (stage, index) =>
    running ? activeIndex > -1 && index < activeIndex : Boolean(stage.ran);
  // A live stage outside the catalogue (the "reset" pre-step) still deserves a
  // label, otherwise the diagram looks frozen at the start of a restart.
  const offCatalogue = running && currentStage && activeIndex === -1;

  return (
    <div className={cx("card cuboid p-5", className)}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="section-title">{title}</h2>
          {showDescriptions && (
            <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
              Extract → Clean → Validate → Join → Score → Load → Diagnose → Heal → Store
            </p>
          )}
        </div>
        {running ? (
          <span className="flex items-center gap-2 text-xs text-neutral-500 dark:text-neutral-400">
            <span className="h-2 w-2 animate-pulse-ring rounded-full bg-emerald-500" />
            running · {STAGE_LABELS[currentStage] || currentStage || "starting"}
            {activeIndex > -1 ? ` · ${Math.round(activeProgress)}%` : ""}
          </span>
        ) : (
          totalSeconds !== null &&
          totalSeconds !== undefined && (
            <span className="font-mono text-xs text-neutral-500 dark:text-neutral-400">
              total {formatDuration(totalSeconds)}
            </span>
          )
        )}
        {!running && refreshing && <RefreshIndicator label="Updating stages" />}
      </div>

      {offCatalogue && (
        <div className="mt-3 border border-neutral-900 px-3 py-2 text-xs font-medium dark:border-neutral-100">
          <p>
            Step 0 · {STAGE_LABELS[currentStage] || currentStage} — clearing previous outputs and
            store state before the run below.
          </p>
          <div className="mt-2 h-1.5 w-full bg-neutral-200 dark:bg-neutral-800">
            <div
              className="h-full bg-emerald-500 transition-[width] duration-300"
              style={{ width: `${activeProgress}%` }}
              role="progressbar"
              aria-valuenow={Math.round(activeProgress)}
              aria-valuemin={0}
              aria-valuemax={100}
            />
          </div>
        </div>
      )}

      <ol className="mt-4 flex flex-wrap items-stretch gap-y-3">
        {stages.map((stage, index) => {
          const done = isDone(stage, index);
          const active = activeIndex === index;
          const label = stage.label || STAGE_LABELS[stage.key] || stage.key;

          return (
            <li key={stage.key} className="flex items-stretch">
              <div
                className={cx(
                  "flex min-w-[9.5rem] flex-col border px-3 py-2 transition-colors",
                  active
                    ? "border-neutral-900 bg-neutral-900 text-white dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900"
                    : done
                      ? "border-neutral-300 bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800/60"
                      : "border-dashed border-neutral-300 text-neutral-400 dark:border-neutral-700 dark:text-neutral-500"
                )}
              >
                <span className="flex items-center gap-2">
                  <span
                    className={cx(
                      "flex h-4 w-4 items-center justify-center border font-mono text-xs leading-none",
                      active
                        ? "border-neutral-100 dark:border-neutral-900"
                        : "border-current"
                    )}
                  >
                    {index + 1}
                  </span>
                  <span className="text-sm font-medium">{label}</span>
                  {active && (
                    <span className="ml-auto h-2 w-2 animate-pulse-ring rounded-full bg-emerald-400" />
                  )}
                </span>
                <span
                  className={cx(
                    "mt-1 font-mono text-xs",
                    active ? "opacity-80" : "opacity-70"
                  )}
                >
                  {active
                    ? `${Math.round(activeProgress)}%`
                    : running && done
                      ? "done"
                      : stage.seconds === null || stage.seconds === undefined
                        ? "—"
                        : formatDuration(stage.seconds)}
                  {!active && !running && stage.share_pct
                    ? ` · ${formatNumber(stage.share_pct)}%`
                    : ""}
                </span>
                {active && (
                  <div className="mt-2 h-1.5 w-full bg-white/20 dark:bg-neutral-900/15">
                    <div
                      className="h-full bg-emerald-400 transition-[width] duration-300 dark:bg-emerald-600"
                      style={{ width: `${activeProgress}%` }}
                      role="progressbar"
                      aria-label={`${label} progress`}
                      aria-valuenow={Math.round(activeProgress)}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    />
                  </div>
                )}
              </div>
              {index < stages.length - 1 && (
                <span
                  aria-hidden="true"
                  className={cx(
                    "flex items-center px-1.5 text-xs",
                    done ? "text-neutral-500 dark:text-neutral-400" : "text-neutral-300 dark:text-neutral-700"
                  )}
                >
                  →
                </span>
              )}
            </li>
          );
        })}
      </ol>

      {showDescriptions && (
        <ul className="mt-4 space-y-1.5 border-t border-neutral-200 pt-3 dark:border-neutral-800">
          {stages.map((stage) => (
            <li key={stage.key} className="flex gap-3 text-xs">
              <span className="w-28 shrink-0 font-medium text-neutral-700 dark:text-neutral-300">
                {stage.label || STAGE_LABELS[stage.key] || stage.key}
              </span>
              <span className="text-neutral-500 dark:text-neutral-400">
                {stage.description}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
