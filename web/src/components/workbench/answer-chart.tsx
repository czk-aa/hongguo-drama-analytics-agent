import { AnswerBarChart } from "@/components/charts/answer-bar-chart";
import { LineChart } from "@/components/charts/line-chart";
import { TrendChart } from "@/components/charts/trend-chart";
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
    const kind = (point as typeof point & { kind?: string }).kind;
    if (kind === "预测") continue;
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
    const latest = data[data.length - 1]?.dt;
    return (
      <LineChart
        height={240}
        labels={data.map((point) => point.dt)}
        series={[
          {
            key: "actual",
            name: "实际",
            values: data.map((point) => (typeof point.actual === "number" ? point.actual : null)),
            color: "hsl(var(--muted-foreground))",
          },
          {
            key: "forecast",
            name: "预测",
            values: data.map((point) => (typeof point.forecast === "number" ? point.forecast : null)),
            color: "hsl(var(--primary))",
            dashed: true,
          },
        ]}
        unit={unit}
        band={{
          lower: data.map((point) => (typeof point.lo80 === "number" ? point.lo80 : null)),
          upper: data.map((point) => (typeof point.hi80 === "number" ? point.hi80 : null)),
        }}
        ariaLabel={`实际值与预测值对比折线图，截止 ${latest || "最新日期"}`}
      />
    );
  }

  if (type === "bar" && rows.length) {
    return <AnswerBarChart rows={rows} columns={columns} unit={unit} />;
  }

  return null;
}
