import { useState } from "react";
import { REPAIR_DESCRIPTIONS } from "../../utils/constants";
import { formatNumber } from "../../utils/helpers";
import StatusBadge from "../common/StatusBadge";

export default function IssueCard({
  issue,
  currentAffected,
  fixed = false,
  fixing = false,
  disabled = false,
  onFix,
}) {
  const [showPatch, setShowPatch] = useState(false);
  const description =
    REPAIR_DESCRIPTIONS[issue.repair_action] || "This fix needs a person to review it.";
  const affected = fixed ? 0 : Number(currentAffected ?? issue.affected_records ?? 0);
  const repaired = fixed || (issue.auto_healable && affected === 0);

  return (
    <article className="card cuboid p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-lg font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
            {issue.issue}
          </h3>
          <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-300">
            {formatNumber(affected)} row{affected === 1 ? "" : "s"} affected
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge value={issue.severity} kind="severity" />
          {repaired ? (
            <StatusBadge value="healed" />
          ) : (
            <StatusBadge value={issue.auto_healable ? "auto-healable" : "needs review"} />
          )}
        </div>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
            Why it happened
          </p>
          <p className="mt-1 text-sm leading-relaxed text-neutral-700 dark:text-neutral-300">
            {issue.root_cause}
          </p>
        </div>
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
            What to do
          </p>
          <p className="mt-1 text-sm leading-relaxed text-neutral-700 dark:text-neutral-300">
            {issue.recommendation}
          </p>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-end justify-between gap-3 border-t border-neutral-200 pt-4 dark:border-neutral-800">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
            {issue.auto_healable ? "Safe automatic fix" : "Needs a person"}
          </p>
          <p className="mt-1 text-sm text-neutral-700 dark:text-neutral-300">{description}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {issue.patch_script && (
            <button
              className="btn-outline px-2 py-1 text-xs"
              onClick={() => setShowPatch((current) => !current)}
            >
              {showPatch ? "Hide repair code" : "Show repair code"}
            </button>
          )}
          {issue.auto_healable && !repaired && (
            <button
              className="btn"
              onClick={() => onFix?.(issue.issue)}
              disabled={disabled || fixing}
              title={`Apply the approved repair for ${issue.issue}.`}
            >
              {fixing ? "Fixing…" : "Fix this problem"}
            </button>
          )}
          {repaired && (
            <span className="text-sm font-semibold text-emerald-700 dark:text-emerald-300">
              No rows left to fix
            </span>
          )}
        </div>
      </div>

      {showPatch && issue.patch_script && (
        <pre className="code-block mt-3">{issue.patch_script}</pre>
      )}
    </article>
  );
}
