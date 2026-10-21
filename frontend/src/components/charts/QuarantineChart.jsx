import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const SHORT_LABELS = {
  "Duplicate Transaction ID": "Duplicate ID",
  "Missing Transaction ID": "Missing ID",
  "Missing Amount": "Missing amount",
  "Negative Amount": "Negative amount",
  "Invalid Account Reference": "Invalid account",
  "Future Transaction Timestamp": "Future timestamp",
  "Invalid Timestamp": "Unparsable date",
  "Missing Location": "Missing location",
  "Invalid Transaction Type": "Bad type",
  "Invalid Status": "Bad status",
};

export default function QuarantineChart({ data = [] }) {
  const points = data.map((row) => ({
    reason: SHORT_LABELS[row.reason] || row.reason,
    total: Number(row.total) || 0,
    repaired: Number(row.repaired) || 0,
    pending: (Number(row.total) || 0) - (Number(row.repaired) || 0),
  }));

  if (points.length === 0) {
    return (
      <p className="py-10 text-center text-sm text-neutral-500 dark:text-neutral-400">
        No quarantined records.
      </p>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={points} margin={{ top: 8, right: 12, bottom: 40, left: -12 }}>
        <CartesianGrid strokeDasharray="2 4" stroke="currentColor" className="text-neutral-200 dark:text-neutral-800" />
        <XAxis
          dataKey="reason"
          tick={{ fontSize: 10 }}
          angle={-28}
          textAnchor="end"
          height={60}
          stroke="currentColor"
          className="text-neutral-500"
        />
        <YAxis tick={{ fontSize: 11 }} stroke="currentColor" className="text-neutral-500" allowDecimals={false} />
        <Tooltip contentStyle={{ fontSize: 12, borderRadius: 0 }} />
        <Bar dataKey="pending" name="Pending" stackId="a" fill="#dc2626" />
        <Bar dataKey="repaired" name="Repaired" stackId="a" fill="#059669">
          {points.map((point) => (
            <Cell key={point.reason} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
