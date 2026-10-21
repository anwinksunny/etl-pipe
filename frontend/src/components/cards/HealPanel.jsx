import { formatNumber, formatPercent } from "../../utils/helpers";
import StatusBadge from "../common/StatusBadge";
import Loader from "../common/Loader";
import TrustGauge from "./TrustGauge";

/**
 * The Auto-Heal control: preview the patch plan, then apply it live.
 * While the job runs, the gauge sweeps live toward the repaired score, then
 * settles on the value reported by the backend.
 */
export default function HealPanel({
  plan,
  planLoading = false,
  batchBefore,
  batchAfter,
  running,
  job,
  lastReport,
  onHeal,
}) {
  const steps = plan?.plan || [];
  const hasHealed = Boolean(lastReport) && Number(batchAfter) > 0;
  const afterScore = hasHealed ? Number(batchAfter) : Number(batchBefore);

  return (
    <div className="card cuboid p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
            Fix rejected rows automatically
          </h2>
          <p className="mt-1 max-w-xl text-sm text-neutral-600 dark:text-neutral-300">
            The AI Advisor made a repair plan for each error type. Running it changes only the
            rows that were held back.
          </p>
        </div>
        <div className="w-48 shrink-0">
          <TrustGauge
            score={afterScore}
            compareTo={hasHealed ? Number(batchBefore) : null}
            sweepTo={running ? 100 : null}
            sweepDuration={15000}
            label="Rejected rows score"
            sub={
              running
                ? "repairing selected batch…"
                : hasHealed
                  ? `was ${formatPercent(batchBefore)} · after repair`
                  : "before repair"
            }
          />
        </div>
      </div>

      {planLoading ? (
        <Loader label="Loading repair plan" />
      ) : steps.length === 0 ? (
        <p className="mt-4 text-sm text-neutral-600 dark:text-neutral-400">
          No rejected batch found. Run the pipeline first.
        </p>
      ) : (
        <div className="mt-4 space-y-2">
          {steps.map((step) => (
            <div
              key={step.reason}
              className="flex flex-wrap items-center justify-between gap-2 border border-neutral-200 px-3 py-2 dark:border-neutral-800"
            >
              <div>
                <p className="text-sm font-medium text-neutral-800 dark:text-neutral-200">{step.reason}</p>
                <p className="text-sm text-neutral-600 dark:text-neutral-400">{step.operation}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs text-neutral-600 dark:text-neutral-400">
                  {formatNumber(step.affected_records)} rows
                </span>
                <StatusBadge value={step.auto_healable ? "auto-healable" : "needs review"} />
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button
          className="btn-danger"
          onClick={onHeal}
          disabled={running}
          title="Apply the approved repairs to the held-back rows."
        >
          Apply approved fixes
        </button>
        <span className="text-sm text-neutral-600 dark:text-neutral-400">
          Only approved fixes are applied. Rows that need a person stay in quarantine.
        </span>
      </div>

      {job && (
        <p className="mt-3 text-sm text-neutral-600 dark:text-neutral-400">
          Job {job.job_id} · {job.status} · {job.detail}
        </p>
      )}

      {lastReport && (
        <div className="mt-4 border-t border-neutral-200 pt-3 dark:border-neutral-800">
          <p className="text-sm font-semibold text-neutral-700 dark:text-neutral-300">
            Last repair · batch {lastReport.batch_id} · rows covered {formatPercent(lastReport.batch_coverage)}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {(lastReport.outcomes || []).map((outcome) => (
              <span
                key={`${outcome.reason}-${outcome.status}`}
                className="flex items-center gap-2 border border-neutral-200 px-2 py-1 text-xs dark:border-neutral-800"
              >
                <StatusBadge value={outcome.status} />
                {outcome.reason} · {formatNumber(outcome.records)}
              </span>
            ))}
          </div>
          <p className="mt-2 text-sm text-neutral-600 dark:text-neutral-400">
            Fixed {formatNumber(lastReport.healed_records)} row(s);{" "}
            {formatNumber(lastReport.refused_records)} still need a person to review.
          </p>
        </div>
      )}
    </div>
  );
}
