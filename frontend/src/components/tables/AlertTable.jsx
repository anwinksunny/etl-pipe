import { formatCurrency, formatDateTimeShort, formatPercent } from "../../utils/helpers";
import StatusBadge from "../common/StatusBadge";
import EmptyState from "../common/EmptyState";

export default function AlertTable({ rows = [], onResolve }) {
  if (rows.length === 0) {
    return (
      <EmptyState
        title="No fraud alerts"
        description="Train the model and run a scoring pass to raise alerts from the transaction stream."
      />
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">Transaction</th>
            <th className="table-head">Account</th>
            <th className="table-head">Amount</th>
            <th className="table-head">Fraud probability</th>
            <th className="table-head">Band</th>
            <th className="table-head">Status</th>
            <th className="table-head">Detected</th>
            <th className="table-head" />
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className="border-b border-neutral-100 dark:border-neutral-800/60">
              <td className="table-cell font-mono text-xs">{row.Transaction_ID}</td>
              <td className="table-cell font-mono text-xs">{row.Account_Number}</td>
              <td className="table-cell font-mono text-xs">{formatCurrency(row.Amount)}</td>
              <td className="table-cell font-mono text-xs">
                {formatPercent((Number(row.fraud_probability) || 0) * 100, 2)}
              </td>
              <td className="table-cell">
                <StatusBadge value={row.risk_band} kind="risk" />
              </td>
              <td className="table-cell">
                <StatusBadge value={row.status} />
              </td>
              <td className="table-cell text-xs">{formatDateTimeShort(row.created_at)}</td>
              <td className="table-cell text-right">
                {onResolve && row.status !== "resolved" && (
                  <button
                    className="btn-outline px-2 py-1 text-xs"
                    onClick={() => onResolve(row.id, "resolved")}
                  >
                    Resolve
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
