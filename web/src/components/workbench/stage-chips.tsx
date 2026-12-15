import {
  Activity,
  BarChart3,
  Ban,
  Database,
  Loader2,
  MessageSquareText,
  Route,
  Search,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { stageLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { StageEvent } from "@/types";

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  route: Route,
  semantic: Database,
  nl2sql: Database,
  rag: Search,
  predict: Sparkles,
  anomaly: Activity,
  forecast: TrendingUp,
  unsupported: Ban,
  chart: BarChart3,
  critic: ShieldCheck,
  answer: MessageSquareText,
};

export function StageChips({
  stages,
  busy,
  done,
}: {
  stages: StageEvent[];
  busy: boolean;
  done: boolean;
}) {
  if (!stages.length) return null;
  return (
    <div className="mb-4 flex flex-wrap items-center gap-1.5" aria-label="分析阶段">
      {stages.map((stage, index) => {
        const Icon = ICONS[stage.node] || Sparkles;
        const isLast = index === stages.length - 1;
        const active = busy && !done && isLast;
        return (
          <Badge
            key={`${stage.node}-${index}`}
            variant={active ? "default" : done ? "success" : "secondary"}
            className={cn("gap-1.5 transition-all", active && "animate-pulse")}
          >
            {active ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Icon className="h-3 w-3" />
            )}
            {stageLabel(stage.node)}
          </Badge>
        );
      })}
    </div>
  );
}
