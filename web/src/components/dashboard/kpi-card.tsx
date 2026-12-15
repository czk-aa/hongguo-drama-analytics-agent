import { Database } from "lucide-react";

import { NumberTicker } from "@/components/magic/number-ticker";
import { ShineBorder } from "@/components/magic/shine-border";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { fmtValue } from "@/lib/format";
import type { Kpi } from "@/types";

function formatKpi(value: number, unit: string) {
  return fmtValue(value, unit);
}

export function KpiCard({ kpi, onSql }: { kpi: Kpi; onSql: () => void }) {
  const numeric = typeof kpi.value === "number" && Number.isFinite(kpi.value);
  return (
    <ShineBorder className="h-full">
      <div className="group flex h-full flex-col gap-2 p-5">
        <div className="flex items-start justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] text-muted-foreground">{kpi.name}</span>
            <Badge variant="secondary" className="bg-muted/70">
              {kpi.mode_label}
            </Badge>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={onSql}
            className="h-6 shrink-0 gap-1 px-1.5 text-[10px] text-muted-foreground opacity-40 transition-opacity hover:opacity-100 group-hover:opacity-100"
            aria-label={`查看${kpi.name}的 SQL 溯源`}
          >
            <Database className="h-3 w-3" />
            SQL
          </Button>
        </div>
        <div className="text-[26px] font-semibold leading-tight tracking-tight">
          {numeric ? (
            <NumberTicker value={kpi.value as number} format={(value) => formatKpi(value, kpi.unit)} />
          ) : (
            kpi.display
          )}
        </div>
        <p className="text-[11px] text-muted-foreground" title={kpi.footnote}>
          {kpi.as_of ? `截至 ${kpi.as_of}` : "区间口径"}
        </p>
      </div>
    </ShineBorder>
  );
}
