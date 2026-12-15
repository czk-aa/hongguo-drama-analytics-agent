import { Database } from "lucide-react";

import { TrendChart } from "@/components/charts/trend-chart";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { Trend } from "@/types";

export function TrendCard({ trend, onSql }: { trend: Trend; onSql: () => void }) {
  return (
    <Card className="border-border/70 bg-card/80 p-4 shadow-none transition-shadow hover:shadow-[0_20px_50px_-36px_hsl(220_20%_10%/0.5)] sm:p-5">
      <div className="mb-2 flex items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold">{trend.title}</h3>
          <p className="text-[11px] text-muted-foreground">
            {trend.metric_id} · {trend.unit}
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={onSql}
          className="h-7 shrink-0 gap-1 px-2 text-[10px] text-muted-foreground"
        >
          <Database className="h-3 w-3" />
          SQL
        </Button>
      </div>
      <TrendChart trend={trend} />
      <p className="mt-2 line-clamp-2 text-[11px] leading-relaxed text-muted-foreground" title={trend.footnote}>
        {trend.footnote}
      </p>
    </Card>
  );
}
