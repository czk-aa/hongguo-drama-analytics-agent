import { AlertTriangle, CheckCircle2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { Alerts } from "@/types";

export function AlertList({ alerts }: { alerts?: Alerts | null }) {
  if (!alerts) return null;
  return (
    <section className="space-y-2">
      <div className="flex items-center gap-2">
        <span className="h-3.5 w-1 rounded-full bg-primary" />
        <h2 className="text-sm font-semibold">
          {alerts.title}
          {alerts.count ? `（${alerts.count} 条）` : "（无）"}
        </h2>
      </div>
      <Card className="space-y-2 border-border/70 bg-card/70 p-3 shadow-none">
        {alerts.events?.length ? (
          alerts.events.map((event, index) => {
            const attribution = event.attribution;
            return (
              <div
                key={`${event.dt}-${index}`}
                className={cn(
                  "rounded-xl border border-border/70 border-l-2 bg-muted/20 px-3 py-2.5 text-xs transition-colors hover:bg-muted/30",
                  event.level === "rule" ? "border-l-primary" : "border-l-amber-500",
                )}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-[11px] text-muted-foreground">{event.dt}</span>
                  <span className="flex-1 text-foreground">{event.brief}</span>
                  <Badge variant={event.level === "rule" ? "default" : "warning"}>
                    {event.level === "rule" ? "规则层" : "统计层"}
                  </Badge>
                </div>
                {attribution && (
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    归因：{attribution.label || attribution.dim || "维度"}
                    {attribution.rows?.length
                      ? ` · ${attribution.rows
                          .slice(0, 3)
                          .map((row) => JSON.stringify(row))
                          .join(" / ")}`
                      : ""}
                  </p>
                )}
                {event.methods?.length ? (
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    判定：{event.methods.join("；")}
                  </p>
                ) : null}
              </div>
            );
          })
        ) : (
          <div className="flex items-center gap-2 px-1 py-2 text-xs text-muted-foreground">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
            {alerts.note}
          </div>
        )}
        {alerts.events?.length ? (
          <p className="flex items-start gap-1.5 px-1 pt-1 text-[11px] text-muted-foreground">
            <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
            {alerts.note}
          </p>
        ) : null}
      </Card>
    </section>
  );
}
