import { formatDuration, formatNumber, formatPercent } from "../../utils/helpers";
import StatusBadge from "../common/StatusBadge";
import EmptyState from "../common/EmptyState";

function modeFor(row) {
  return String(row.spark_master || "").startsWith("spark://") ? "Cluster" : "Local";
}

export default function RunTable({ rows = [] }) {
  if (rows.length === 0) {
    return (
      <EmptyState
        title="No pipeline runs yet"
        description="Start a run above to see its row counts, trust score and processing time."
      />
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">Run</th>
            <th className="table-head">Status</th>
            <th className="table-head">Rows read</th>
            <th className="table-head">Held back</th>
            <th className="table-head">Trust</th>
            <th className="table-head">Time</th>
            <th className="table-head">Mode</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.run_id}
              className="border-b border-neutral-100 transition-colors hover:bg-neutral-50 dark:border-neutral-800/60 dark:hover:bg-neutral-800/40"
            >
              <td className="table-cell font-mono text-xs">{row.run_id}</td>
              <td className="table-cell">
                <StatusBadge value={row.status} />
              </td>
              <td className="table-cell font-mono text-xs">{formatNumber(row.total_records)}</td>
              <td className="table-cell font-mono text-xs">
                {formatNumber(row.quarantined_records)}
              </td>
              <td className="table-cell font-mono text-xs">
                {formatPercent(row.trust_overall, 1)}
              </td>
              <td className="table-cell font-mono text-xs">
                {formatDuration(row.duration_seconds)}
              </td>
              <td className="table-cell text-xs font-semibold">{modeFor(row)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
