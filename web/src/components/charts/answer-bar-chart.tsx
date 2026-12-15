import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ChartTooltip } from "@/components/charts/chart-tooltip";
import { columnLabel, fmtValue } from "@/lib/format";

function labelValue(key: string, value: unknown): string {
  if (key.endsWith("_id") && value !== null && value !== undefined) {
    return `${columnLabel(key)} ${String(value)}`;
  }
  return String(value ?? "—");
}

export function AnswerBarChart({
  rows,
  columns,
  unit,
}: {
  rows: Record<string, unknown>[];
  columns: string[];
  unit?: string;
}) {
  const labelKey = columns.find((key) => key !== "value") || "dt";
  const data = rows.slice(0, 12).map((row) => ({
    label: labelValue(labelKey, row[labelKey]),
    value: Number(row.value),
  }));

  if (!data.length) return null;

  const height = Math.max(180, Math.min(360, data.length * 34 + 24));
  return (
    <div className="w-full" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 20, left: 0, bottom: 0 }}>
          <CartesianGrid horizontal={false} stroke="hsl(var(--border))" strokeDasharray="3 3" />
          <XAxis
            type="number"
            tickFormatter={(value) => fmtValue(value, unit)}
            tickLine={false}
            axisLine={false}
            tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 10 }}
          />
          <YAxis
            type="category"
            dataKey="label"
            width={92}
            tickLine={false}
            axisLine={false}
            tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 11 }}
          />
          <Tooltip
            content={<ChartTooltip unit={unit} />}
            cursor={{ fill: "hsl(var(--muted) / 0.5)" }}
          />
          <Bar
            dataKey="value"
            fill="hsl(var(--primary))"
            radius={[0, 6, 6, 0]}
            barSize={16}
            animationDuration={550}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
