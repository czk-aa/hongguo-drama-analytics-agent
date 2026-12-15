import { useId, useMemo, useState } from "react";

import { useChartWidth } from "@/components/charts/use-chart-width";
import { clamp, monotonePath, niceScale, round, segments } from "@/lib/chart";
import { fmtAxis, fmtValue, shortDate } from "@/lib/format";

export interface LineSeries {
  key: string;
  name: string;
  values: Array<number | null>;
  color: string;
  dashed?: boolean;
}

interface LineChartProps {
  labels: string[];
  series: LineSeries[];
  unit?: string;
  height?: number;
  area?: boolean;
  band?: { lower: Array<number | null>; upper: Array<number | null> };
  formatX?: (label: string) => string;
  ariaLabel?: string;
}

const PAD = { top: 12, right: 14, bottom: 22, left: 54 };

export function LineChart({
  labels,
  series,
  unit,
  height = 220,
  area = false,
  band,
  formatX = shortDate,
  ariaLabel,
}: LineChartProps) {
  const { ref, width } = useChartWidth<HTMLDivElement>();
  const gradientId = `line-${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const [active, setActive] = useState<number | null>(null);

  const scale = useMemo(
    () =>
      niceScale([
        ...series.flatMap((item) =>
          item.values.filter((value): value is number => typeof value === "number" && Number.isFinite(value)),
        ),
        ...(band ? [...band.lower, ...band.upper] : []).filter(
          (value): value is number => typeof value === "number" && Number.isFinite(value),
        ),
      ]),
    [series, band],
  );

  const count = labels.length;
  const innerW = Math.max(0, width - PAD.left - PAD.right);
  const innerH = Math.max(0, height - PAD.top - PAD.bottom);
  const span = scale.max - scale.min || 1;
  const xAt = (index: number) => PAD.left + (count > 1 ? (innerW * index) / (count - 1) : innerW / 2);
  const yAt = (value: number) => round(PAD.top + innerH * (1 - (value - scale.min) / span), 2);
  const baseline = PAD.top + innerH;

  const paths = useMemo(
    () =>
      series.map((item) => ({
        key: item.key,
        line: segments(item.values).map((segment) =>
          monotonePath(segment.map((point) => ({ x: xAt(point.index), y: yAt(point.value) }))),
        ),
      })),
    // xAt / yAt 由宽度、点位数与刻度派生，显式列全依赖
    [series, width, scale.min, scale.max, height, count],
  );

  const areaPath = useMemo(() => {
    if (!area) return "";
    const first = segments(series[0]?.values || [])[0];
    if (!first || first.length < 2) return "";
    const points = first.map((point) => ({ x: xAt(point.index), y: yAt(point.value) }));
    return `${monotonePath(points)} L${round(points[points.length - 1].x)},${baseline} L${round(points[0].x)},${baseline} Z`;
    // 同上：几何只随数据、宽度与刻度变化
  }, [area, series, width, scale.min, scale.max, height, count]);

  const bandPath = useMemo(() => {
    if (!band) return "";
    const runs: Array<Array<{ x: number; hi: number; lo: number }>> = [];
    let run: Array<{ x: number; hi: number; lo: number }> = [];
    labels.forEach((_, index) => {
      const lo = band.lower[index];
      const hi = band.upper[index];
      if (typeof lo === "number" && typeof hi === "number" && Number.isFinite(lo) && Number.isFinite(hi)) {
        run.push({ x: xAt(index), hi: yAt(hi), lo: yAt(lo) });
      } else if (run.length) {
        runs.push(run);
        run = [];
      }
    });
    if (run.length) runs.push(run);
    return runs
      .filter((points) => points.length >= 2)
      .map((points) => {
        const [first, ...rest] = points;
        const top = rest.map((point) => `L${round(point.x)},${round(point.hi)}`).join(" ");
        const bottom = [...points]
          .reverse()
          .map((point) => `L${round(point.x)},${round(point.lo)}`)
          .join(" ");
        return `M${round(first.x)},${round(first.hi)} ${top} ${bottom} Z`;
      })
      .join(" ");
    // 区间带只随数据、宽度与刻度变化
  }, [band, labels.length, width, scale.min, scale.max, height]);

  const xTickIndices = useMemo(() => {
    if (count < 2) return [0];
    const maxTicks = Math.max(2, Math.floor(innerW / 72));
    const step = Math.max(1, Math.ceil((count - 1) / Math.max(1, maxTicks - 1)));
    const indices: number[] = [];
    for (let index = 0; index < count; index += step) indices.push(index);
    if (indices[indices.length - 1] !== count - 1) {
      if (count - 1 - indices[indices.length - 1] < step / 2) indices.pop();
      indices.push(count - 1);
    }
    return indices;
  }, [count, innerW]);

  const hovered = active !== null ? series.map((item) => item.values[active]) : [];
  const hasHoveredValue = hovered.some((value) => typeof value === "number" && Number.isFinite(value));

  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label={ariaLabel} className="animate-in fade-in duration-500">
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="hsl(var(--primary))" stopOpacity={0.35} />
              <stop offset="100%" stopColor="hsl(var(--primary))" stopOpacity={0.02} />
            </linearGradient>
          </defs>

          {scale.ticks.map((tick) => (
            <g key={tick}>
              <line
                x1={PAD.left}
                y1={yAt(tick)}
                x2={PAD.left + innerW}
                y2={yAt(tick)}
                stroke="hsl(var(--border))"
                strokeDasharray="3 3"
                strokeOpacity={0.7}
              />
              <text
                x={PAD.left - 8}
                y={yAt(tick)}
                textAnchor="end"
                dominantBaseline="middle"
                fontSize={10}
                fill="hsl(var(--muted-foreground))"
              >
                {fmtAxis(tick, unit)}
              </text>
            </g>
          ))}

          {bandPath && <path d={bandPath} fill="hsl(var(--primary))" fillOpacity={0.12} />}

          {areaPath && <path d={areaPath} fill={`url(#${gradientId})`} />}

          {paths.map((item) => {
            const config = series.find((entry) => entry.key === item.key);
            if (!config) return null;
            return item.line.map((path, index) => (
              <path
                key={`${item.key}-${index}`}
                d={path}
                fill="none"
                stroke={config.color}
                strokeWidth={2}
                strokeLinecap="round"
                strokeDasharray={config.dashed ? "5 4" : undefined}
              />
            ));
          })}

          {xTickIndices.map((index) => {
            const anchor = index === 0 ? "start" : index === count - 1 ? "end" : "middle";
            return (
              <text
                key={index}
                x={clamp(xAt(index), PAD.left, PAD.left + innerW)}
                y={height - 6}
                textAnchor={anchor}
                fontSize={10}
                fill="hsl(var(--muted-foreground))"
              >
                {formatX(labels[index])}
              </text>
            );
          })}

          {active !== null && hasHoveredValue && (
            <line
              x1={xAt(active)}
              y1={PAD.top}
              x2={xAt(active)}
              y2={baseline}
              stroke="hsl(var(--border))"
              strokeWidth={1}
            />
          )}

          {active !== null &&
            series.map((item) => {
              const value = item.values[active];
              if (typeof value !== "number" || !Number.isFinite(value)) return null;
              return (
                <circle key={item.key} cx={xAt(active)} cy={yAt(value)} r={4} fill={item.color} />
              );
            })}

          <rect
            x={PAD.left}
            y={PAD.top}
            width={innerW}
            height={innerH}
            fill="transparent"
            onPointerMove={(event) => {
              const rect = event.currentTarget.getBoundingClientRect();
              const ratio = rect.width > 0 ? (event.clientX - rect.left) / rect.width : 0;
              setActive(clamp(Math.round(ratio * (count - 1)), 0, count - 1));
            }}
            onPointerLeave={() => setActive(null)}
          />
        </svg>
      )}

      {active !== null && hasHoveredValue && (
        <div
          className="pointer-events-none absolute top-1 z-10 min-w-[128px] -translate-x-1/2 animate-in fade-in rounded-xl border border-border/80 bg-popover/95 px-3 py-2 text-xs shadow-xl backdrop-blur duration-150"
          style={{ left: clamp(xAt(active), 76, Math.max(76, width - 76)) }}
        >
          <p className="mb-1 text-muted-foreground">{labels[active]}</p>
          {series.map((item) => {
            const value = item.values[active];
            if (typeof value !== "number" || !Number.isFinite(value)) return null;
            return (
              <p key={item.key} className="flex items-baseline justify-between gap-3">
                <span className="text-[11px] text-muted-foreground">{item.name}</span>
                <span className="font-semibold tabular-nums text-foreground">{fmtValue(value, unit)}</span>
              </p>
            );
          })}
        </div>
      )}
    </div>
  );
}
