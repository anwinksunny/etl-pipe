import { formatCurrency, formatDateTimeShort, formatPercent } from "../../utils/helpers";
import StatusBadge from "../common/StatusBadge";
import EmptyState from "../common/EmptyState";

export default function TransactionTable({ rows = [] }) {
  if (rows.length === 0) {
    return (
      <EmptyState
        title="No transactions stored"
        description="The clean transactions are mirrored into PostgreSQL/SQLite during each pipeline run."
      />
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">Transaction</th>
            <th className="table-head">Customer</th>
            <th className="table-head">Account</th>
            <th className="table-head">Type</th>
            <th className="table-head">Amount</th>
            <th className="table-head">City</th>
            <th className="table-head">Status</th>
            <th className="table-head">Fraud</th>
            <th className="table-head">Timestamp</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.Transaction_ID} className="border-b border-neutral-100 dark:border-neutral-800/60">
              <td className="table-cell font-mono text-xs">{row.Transaction_ID}</td>
              <td className="table-cell">{row.Customer_Name || "—"}</td>
              <td className="table-cell font-mono text-xs">{row.Account_Number}</td>
              <td className="table-cell">{row.Transaction_Type}</td>
              <td className="table-cell font-mono text-xs">{formatCurrency(row.Amount)}</td>
              <td className="table-cell">{row.Location_City}</td>
              <td className="table-cell">{row.Status}</td>
              <td className="table-cell">
                {row.fraud_flag ? (
                  <StatusBadge value={row.risk_band || "flagged"} kind="risk" />
                ) : row.fraud_probability !== null && row.fraud_probability !== undefined ? (
                  <span className="font-mono text-xs text-neutral-500 dark:text-neutral-400">
                    {formatPercent((Number(row.fraud_probability) || 0) * 100, 1)}
                  </span>
                ) : (
                  <span className="text-xs text-neutral-400">—</span>
                )}
              </td>
              <td className="table-cell text-xs">{formatDateTimeShort(row.Timestamp)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
