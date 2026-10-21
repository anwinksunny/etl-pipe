import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatDateTimeShort } from "../../utils/helpers";

export default function TrustTrendChart({ data = [] }) {
  const points = data.map((row) => ({
    label: formatDateTimeShort(row.recorded_at),
    overall: Number(row.overall) || 0,
    stage: row.stage,
  }));

  if (points.length === 0) {
    return (
      <p className="py-10 text-center text-sm text-neutral-500 dark:text-neutral-400">
        No trust score history yet.
      </p>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={points} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
        <CartesianGrid strokeDasharray="2 4" stroke="currentColor" className="text-neutral-200 dark:text-neutral-800" />
        <XAxis dataKey="label" tick={{ fontSize: 11 }} stroke="currentColor" className="text-neutral-500" minTickGap={24} />
        <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} stroke="currentColor" className="text-neutral-500" />
        <Tooltip
          contentStyle={{ fontSize: 12, borderRadius: 0 }}
          labelStyle={{ fontSize: 11 }}
          formatter={(value) => [`${value}%`, "Raw score"]}
        />
        <ReferenceLine y={90} stroke="#059669" strokeDasharray="4 4" />
        <Line
          type="monotone"
          dataKey="overall"
          stroke="#0ea5e9"
          strokeWidth={2}
          dot={{ r: 3 }}
          activeDot={{ r: 5 }}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
