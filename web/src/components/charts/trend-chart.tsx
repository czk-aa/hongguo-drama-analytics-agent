import { LineChart } from "@/components/charts/line-chart";
import type { Trend } from "@/types";

export function TrendChart({ trend, height = 220 }: { trend: Trend; height?: number }) {
  const rows = (trend.rows || []).filter((row) => row.value !== null && row.value !== undefined);

  if (rows.length < 2) {
    return (
      <div className="flex h-[220px] items-center justify-center text-xs text-muted-foreground">
        数据点不足，未生成图表
      </div>
    );
  }

  return (
    <LineChart
      height={height}
      labels={rows.map((row) => row.dt)}
      series={[
        {
          key: "value",
          name: trend.name || trend.title,
          values: rows.map((row) => Number(row.value)),
          color: "hsl(var(--primary))",
        },
      ]}
      unit={trend.unit}
      area
      ariaLabel={`${trend.title}趋势图，${rows[0].dt} 至 ${rows[rows.length - 1].dt}`}
    />
  );
}
