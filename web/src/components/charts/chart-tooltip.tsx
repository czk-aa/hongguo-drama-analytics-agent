import { fmtValue } from "@/lib/format";

interface TooltipPayload {
  value?: number | string;
  name?: string;
  dataKey?: string;
  payload?: Record<string, unknown>;
}

export function ChartTooltip({
  active,
  payload,
  label,
  unit,
}: {
  active?: boolean;
  payload?: TooltipPayload[];
  label?: string | number;
  unit?: string;
}) {
  if (!active || !payload?.length) return null;
  const value = payload[0]?.value;
  return (
    <div className="rounded-xl border border-border/80 bg-popover/95 px-3 py-2 text-xs shadow-xl backdrop-blur">
      <p className="mb-1 text-muted-foreground">{label}</p>
      <p className="font-semibold text-foreground">{fmtValue(value, unit)}</p>
    </div>
  );
}
