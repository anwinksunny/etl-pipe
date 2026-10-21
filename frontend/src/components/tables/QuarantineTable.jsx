import { formatCurrency } from "../../utils/helpers";
import EmptyState from "../common/EmptyState";

export default function QuarantineTable({
  rows = [],
  onSelect,
  selectedIds,
  onToggle,
  disabled = false,
}) {
  const selectable = selectedIds instanceof Set && Boolean(onToggle);
  if (rows.length === 0) {
    return (
      <EmptyState
        title="No held-back rows"
        description="Run the pipeline, or change the filter above to see other rows."
      />
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            {selectable && <th className="table-head w-10" aria-label="Select" />}
            <th className="table-head">Transaction</th>
            <th className="table-head">Account</th>
            <th className="table-head">Amount</th>
            <th className="table-head">Reason</th>
            <th className="table-head">Status</th>
            <th className="table-head" />
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id || row.Transaction_ID} className="border-b border-neutral-100 dark:border-neutral-800/60">
              {selectable && (
                <td className="table-cell w-10">
                  <input
                    type="checkbox"
                    checked={Boolean(row.Transaction_ID) && selectedIds.has(row.Transaction_ID)}
                    onChange={() => onToggle(row.Transaction_ID)}
                    disabled={disabled || !row.Transaction_ID}
                    aria-label={`Select ${row.Transaction_ID || "record"}`}
                  />
                </td>
              )}
              <td className="table-cell font-mono text-xs">{row.Transaction_ID || "—"}</td>
              <td className="table-cell font-mono text-xs">{row.Account_Number || "—"}</td>
              <td className="table-cell font-mono text-xs">{formatCurrency(row.Amount)}</td>
              <td className="table-cell">{row.Quarantine_Reason}</td>
              <td className="table-cell">
                <span
                  className={`inline-flex border px-2 py-0.5 text-xs font-semibold ${
                    row.repaired
                      ? "border-emerald-600 bg-emerald-600 text-white"
                      : "border-red-600 bg-red-600 text-white"
                  }`}
                >
                  {row.repaired ? "Fixed" : "Needs review"}
                </span>
              </td>
              <td className="table-cell text-right">
                {onSelect && (
                  <button className="btn-outline px-2 py-1 text-xs" onClick={() => onSelect(row)}>
                    Inspect
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
