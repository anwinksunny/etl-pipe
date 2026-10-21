import {
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
} from "recharts";

const DIMENSIONS = ["Completeness", "Validity", "Consistency", "Uniqueness", "Accuracy"];

export default function DimensionChart({ scores = {}, compareScores = null }) {
  const data = DIMENSIONS.map((dimension) => ({
    dimension,
    score: Number(scores[dimension]) || 0,
    baseline: compareScores ? Number(compareScores[dimension]) || 0 : undefined,
  }));

  return (
    <ResponsiveContainer width="100%" height={260}>
      <RadarChart data={data} outerRadius="72%">
        <PolarGrid stroke="currentColor" className="text-neutral-200 dark:text-neutral-800" />
        <PolarAngleAxis dataKey="dimension" tick={{ fontSize: 11 }} stroke="currentColor" className="text-neutral-500" />
        <PolarRadiusAxis domain={[0, 100]} tick={{ fontSize: 9 }} stroke="currentColor" className="text-neutral-400" />
        <Tooltip contentStyle={{ fontSize: 12, borderRadius: 0 }} />
        {compareScores && (
          <Radar name="Before" dataKey="baseline" stroke="#a3a3a3" fill="#a3a3a3" fillOpacity={0.2} />
        )}
        <Radar name="After" dataKey="score" stroke="#059669" fill="#059669" fillOpacity={0.35} />
      </RadarChart>
    </ResponsiveContainer>
  );
}
