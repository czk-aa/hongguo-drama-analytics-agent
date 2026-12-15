import { BarChart } from "@/components/charts/bar-chart";
import { columnLabel } from "@/lib/format";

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
  return <BarChart data={data} unit={unit} height={height} ariaLabel="指标对比柱状图" />;
}
