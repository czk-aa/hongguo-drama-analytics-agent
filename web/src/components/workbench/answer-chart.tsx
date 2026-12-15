import {
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ChartTooltip } from "@/components/charts/chart-tooltip";
import { AnswerBarChart } from "@/components/charts/answer-bar-chart";
import { TrendChart } from "@/components/charts/trend-chart";
import { fmtAxis, shortDate } from "@/lib/format";
import type { AskDone, Trend } from "@/types";

interface BandPoint {
  dt: string;
  actual?: number;
  forecast?: number;
  lo80?: number;
  hi80?: number;
}

function forecastData(done: AskDone): BandPoint[] {
  const map = new Map<string, BandPoint>();
  for (const point of done.series || []) {
    map.set(point.dt, { dt: point.dt, actual: Number(point.value) });
  }
  for (const row of done.rows || []) {
    const dt = String(row.dt ?? "");
    if (!dt) continue;
    const existing = map.get(dt) || { dt };
    existing.forecast = Number(row.value);
    if (row.lo80 !== undefined) existing.lo80 = Number(row.lo80);
    if (row.hi80 !== undefined) existing.hi80 = Number(row.hi80);
    map.set(dt, existing);
  }
  return [...map.values()].sort((a, b) => a.dt.localeCompare(b.dt));
}

export function AnswerChart({ done }: { done: AskDone }) {
  const type = done.chart?.chart_type;
  const unit =
    done.unit ||
    (done.forecast as { unit?: string } | null | undefined)?.unit ||
    "";
  const rows = done.rows || [];
  const columns = done.columns || [];

  if (!type || type === "none") return null;

  if (type === "line") {
    const points = done.series?.length ? done.series : (rows as unknown as Trend["rows"]);
    if (!points?.length) return null;
    return (
      <TrendChart
        trend={{
          metric_id: done.metric_id || "",
          name: done.metric_name || "",
          title: done.metric_name || "趋势",
          unit,
          rows: points,
          footnote: "",
          sql: done.sql || "",
        }}
      />
    );
  }

  if (type === "line_band") {
    const data = forecastData(done);
    if (!data.length) return null;
    return (
      <div className="h-[240px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 12, right: 12, left: 0, bottom: 0 }}>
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
              width={54}
              domain={["auto", "auto"]}
              tickFormatter={(value) => fmtAxis(Number(value), unit)}
              tickLine={false}
              axisLine={false}
              tick={{ fill: "hsl(var(--muted-foreground))", fontSize: 10 }}
            />
            <Tooltip content={<ChartTooltip unit={unit} />} />
            <Line
              type="monotone"
              dataKey="actual"
              name="实际"
              stroke="hsl(var(--muted-foreground))"
              strokeWidth={2}
              dot={false}
              connectNulls
              animationDuration={600}
            />
            <Line
              type="monotone"
              dataKey="forecast"
              name="预测"
              stroke="hsl(var(--primary))"
              strokeWidth={2}
              strokeDasharray="5 4"
              dot={false}
              connectNulls
              animationDuration={600}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    );
  }

  if (type === "bar" && rows.length) {
    return <AnswerBarChart rows={rows} columns={columns} unit={unit} />;
  }

  return null;
}
