import { formatCurrency, formatDateTimeShort, formatPercent } from "../../utils/helpers";
import EmptyState from "../common/EmptyState";
import StatusBadge from "../common/StatusBadge";

function parseReasons(value) {
  if (Array.isArray(value)) return value;
  if (!value) return [];
  try {
    const parsed = JSON.parse(value);
    return Array.isArray(parsed) ? parsed : [String(parsed)];
  } catch {
    return [String(value)];
  }
}

function probabilityTone(probability) {
  const value = Number(probability) || 0;
  if (value >= 0.9) return "bg-red-600";
  if (value >= 0.7) return "bg-amber-500";
  return "bg-neutral-400";
}

export default function FraudAlertTable({ rows = [], onSelect }) {
  if (rows.length === 0) {
    return (
      <EmptyState
        title="No alerts match these filters"
        description="Change the status or risk filter, or run a new fraud scoring pass."
      />
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">Risk</th>
            <th className="table-head">Transaction</th>
            <th className="table-head">Account</th>
            <th className="table-head">Amount</th>
            <th className="table-head">Probability</th>
            <th className="table-head">Why flagged</th>
            <th className="table-head">Status</th>
            <th className="table-head">Created</th>
            <th className="table-head" />
          </tr>
        </thead>
        <tbody>
          {rows.map((alert) => {
            const reasons = parseReasons(alert.reasons);
            const probability = Number(alert.fraud_probability) || 0;
            return (
              <tr
                key={alert.id}
                onClick={() => onSelect?.(alert)}
                className="cursor-pointer border-b border-neutral-100 transition-colors hover:bg-neutral-50 dark:border-neutral-800/60 dark:hover:bg-neutral-900/60"
              >
                <td className="table-cell">
                  <StatusBadge value={alert.risk_band || "info"} kind="risk" />
                </td>
                <td className="table-cell font-mono text-xs">{alert.transaction_id}</td>
                <td className="table-cell font-mono text-xs">{alert.account_number}</td>
                <td className="table-cell font-mono text-xs">{formatCurrency(alert.amount)}</td>
                <td className="table-cell">
                  <div className="flex items-center gap-2">
                    <span className="w-14 font-mono text-xs">
                      {formatPercent(probability * 100, 1)}
                    </span>
                    <span className="h-1.5 w-16 overflow-hidden bg-neutral-200 dark:bg-neutral-800">
                      <span
                        className={`block h-full ${probabilityTone(probability)}`}
                        style={{ width: `${Math.min(probability * 100, 100)}%` }}
                      />
                    </span>
                  </div>
                </td>
                <td className="table-cell max-w-[18rem] truncate text-xs" title={reasons.join(", ")}>
                  {reasons[0] || "Flagged by the model"}
                </td>
                <td className="table-cell">
                  <StatusBadge value={alert.status || "open"} />
                </td>
                <td className="table-cell text-xs">{formatDateTimeShort(alert.created_at)}</td>
                <td className="table-cell text-right">
                  <button
                    type="button"
                    className="btn-outline px-2 py-1 text-xs"
                    onClick={(event) => {
                      event.stopPropagation();
                      onSelect?.(alert);
                    }}
                  >
                    Review
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export { parseReasons };
