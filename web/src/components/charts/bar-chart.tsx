import { useMemo, useState } from "react";

import { useChartWidth } from "@/components/charts/use-chart-width";
import { clamp, niceScale, round } from "@/lib/chart";
import { fmtAxis, fmtValue } from "@/lib/format";

export interface BarDatum {
  label: string;
  value: number;
}

interface BarChartProps {
  data: BarDatum[];
  unit?: string;
  height: number;
  ariaLabel?: string;
}

const PAD = { top: 8, right: 20, bottom: 24, left: 92 };

export function BarChart({ data, unit, height, ariaLabel }: BarChartProps) {
  const { ref, width } = useChartWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);

  const scale = useMemo(() => niceScale([0, ...data.map((item) => item.value)]), [data]);
  const innerW = Math.max(0, width - PAD.left - PAD.right);
  const innerH = Math.max(0, height - PAD.top - PAD.bottom);
  const span = scale.max - scale.min || 1;
  const rowH = data.length ? innerH / data.length : innerH;
  const barH = Math.max(6, Math.min(16, rowH * 0.52));
  const xAt = (value: number) => round(PAD.left + (innerW * (value - scale.min)) / span, 2);
  const zeroX = xAt(0);

  const activeItem = active !== null ? data[active] : null;

  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label={ariaLabel} className="animate-in fade-in duration-500">
          {scale.ticks.map((tick) => (
            <g key={tick}>
              <line
                x1={xAt(tick)}
                y1={PAD.top}
                x2={xAt(tick)}
                y2={PAD.top + innerH}
                stroke="hsl(var(--border))"
                strokeDasharray="3 3"
                strokeOpacity={0.7}
              />
              <text
                x={xAt(tick)}
                y={height - 6}
                textAnchor="middle"
                fontSize={10}
                fill="hsl(var(--muted-foreground))"
              >
                {fmtAxis(tick, unit)}
              </text>
            </g>
          ))}

          {data.map((item, index) => {
            const centerY = PAD.top + rowH * index + rowH / 2;
            const top = centerY - barH / 2;
            const start = xAt(Math.min(item.value, 0));
            const end = xAt(Math.max(item.value, 0));
            const barWidth = Math.max(1, end - start);
            const isActive = active === index;
            const label = item.label.length > 10 ? `${item.label.slice(0, 10)}…` : item.label;
            return (
              <g
                key={`${item.label}-${index}`}
                onPointerEnter={() => setActive(index)}
                onPointerLeave={() => setActive(null)}
              >
                <rect
                  x={PAD.left}
                  y={PAD.top + rowH * index}
                  width={innerW}
                  height={rowH}
                  fill={isActive ? "hsl(var(--muted) / 0.5)" : "transparent"}
                />
                <text
                  x={PAD.left - 8}
                  y={centerY}
                  textAnchor="end"
                  dominantBaseline="middle"
                  fontSize={11}
                  fill="hsl(var(--muted-foreground))"
                >
                  {label}
                  <title>{item.label}</title>
                </text>
                <rect
                  x={start}
                  y={top}
                  width={barWidth}
                  height={barH}
                  rx={Math.min(4, barWidth / 2)}
                  fill="hsl(var(--primary))"
                  fillOpacity={isActive ? 1 : 0.88}
                />
              </g>
            );
          })}

          <line
            x1={zeroX}
            y1={PAD.top}
            x2={zeroX}
            y2={PAD.top + innerH}
            stroke="hsl(var(--border))"
            strokeOpacity={0.9}
          />
        </svg>
      )}

      {activeItem && (
        <div
          className="pointer-events-none absolute top-1 z-10 min-w-[120px] -translate-x-1/2 animate-in fade-in rounded-xl border border-border/80 bg-popover/95 px-3 py-2 text-xs shadow-xl backdrop-blur duration-150"
          style={{ left: clamp(xAt(activeItem.value), 76, Math.max(76, width - 76)) }}
        >
          <p className="mb-1 text-muted-foreground">{activeItem.label}</p>
          <p className="font-semibold tabular-nums text-foreground">{fmtValue(activeItem.value, unit)}</p>
        </div>
      )}
    </div>
  );
}
