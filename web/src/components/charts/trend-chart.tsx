import { useId } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ChartTooltip } from "@/components/charts/chart-tooltip";
import { fmtAxis, shortDate } from "@/lib/format";
import type { Trend } from "@/types";

export function TrendChart({ trend }: { trend: Trend }) {
  const gradientId = `trend-${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const data = (trend.rows || [])
    .filter((row) => row.value !== null && row.value !== undefined)
    .map((row) => ({ dt: row.dt, value: Number(row.value) }));

  if (data.length < 2) {
    return (
      <div className="flex h-[220px] items-center justify-center text-xs text-muted-foreground">
        数据点不足，未生成图表
      </div>
    );
  }

  return (
    <div className="h-[220px] w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 12, right: 12, left: 0, bottom: 0 }}>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="hsl(var(--primary))" stopOpacity={0.35} />
              <stop offset="100%" stopColor="hsl(var(--primary))" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="hsl(var(--border))" strokeDasharray="3 3" />
          <XAxis
            dataKey="dt"
            tickFormatter={shortDate}
            tickLine={false}
            axisLine={false}
            tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 10 }}
            minTickGap={24}
          />
          <YAxis
            width={52}
            domain={["auto", "auto"]}
            tickFormatter={(value) => fmtAxis(Number(value), trend.unit)}
            tickLine={false}
            axisLine={false}
            tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 10 }}
          />
          <Tooltip
            content={<ChartTooltip unit={trend.unit} />}
            cursor={{ stroke: "hsl(var(--border))" }}
          />
          <Area
            type="monotone"
            dataKey="value"
            stroke="hsl(var(--primary))"
            strokeWidth={2}
            fill={`url(#${gradientId})`}
            activeDot={{ r: 4, strokeWidth: 0, fill: "hsl(var(--primary))" }}
            dot={false}
            animationDuration={600}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
