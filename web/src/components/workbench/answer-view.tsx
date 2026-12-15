import { AlertTriangle, ShieldCheck } from "lucide-react";

import { AnswerChart } from "@/components/workbench/answer-chart";
import { ResultTable } from "@/components/workbench/result-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  routeLabel,
  parseAnswer,
  fmtValue,
  fmtChange,
  columnLabel,
} from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AskDone } from "@/types";

interface AnomalyItem {
  anomaly?: {
    metric_name?: string;
    dt?: string;
    baseline_dt?: string;
    value?: number;
    change_pct?: number;
    level?: string;
    method?: string;
  };
  unit?: string;
  attribution?: {
    dim?: string;
    rows?: Array<{ dim_value?: unknown; value?: number; delta?: number }>;
    note?: string;
  };
}

function confidenceText(value?: number) {
  return typeof value === "number" ? `${Math.round(value * 100)}%` : "—";
}

export function AnswerView({
  done,
  elapsed,
  onSql,
}: {
  done: AskDone;
  elapsed?: number;
  onSql: () => void;
}) {
  const sections = parseAnswer(done.answer);
  const anomalies = Array.isArray(done.anomalies) ? (done.anomalies as AnomalyItem[]) : [];
  const issues = done.critic?.issues || [];
  const unit = done.unit || (done.forecast as { unit?: string } | undefined)?.unit || "";
  const hasTable = (done.rows?.length || 0) > 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
        <Badge variant="outline" className="border-primary/30 bg-primary/5 text-primary">
          {routeLabel(done.route)}
        </Badge>
        {done.metric_name && <span>{done.metric_name}</span>}
        <span>置信度 {confidenceText(done.confidence)}</span>
        {typeof elapsed === "number" && <span>用时 {elapsed.toFixed(1)}s</span>}
        {done.route_reason && <span className="truncate">· {done.route_reason}</span>}
      </div>

      <div className="space-y-2.5 text-[14px] leading-7">
        {sections.map((section, index) => (
          <div key={`${section.label || "section"}-${index}`} className="flex gap-2">
            {section.label && (
              <span
                className={cn(
                  "shrink-0 font-semibold",
                  section.label === "结论" ? "text-primary" : "text-foreground/80",
                )}
              >
                {section.label}
              </span>
            )}
            <div className="min-w-0 flex-1 space-y-1 text-foreground/90">
              {section.lines.map((line, lineIndex) => {
                const bullet = line.trimStart().startsWith("-");
                return (
                  <p
                    key={lineIndex}
                    className={cn(
                      "whitespace-pre-wrap break-words",
                      bullet && "border-l-2 border-border pl-3 text-foreground/80",
                    )}
                  >
                    {line}
                  </p>
                );
              })}
            </div>
          </div>
        ))}
        {!sections.length && (
          <p className="whitespace-pre-wrap text-muted-foreground">（无回答）</p>
        )}
      </div>

      {anomalies.length > 0 && (
        <div className="space-y-2">
          {anomalies.map((item, index) => {
            const info = item.anomaly || {};
            const rows = item.attribution?.rows || [];
            const dimLabel = columnLabel(item.attribution?.dim || "");
            return (
              <div
                key={`${info.dt || "anomaly"}-${index}`}
                className={cn(
                  "rounded-xl border border-border/70 border-l-2 bg-muted/25 p-3 text-xs",
                  info.level === "rule" ? "border-l-primary" : "border-l-amber-500",
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium text-foreground">
                    {info.dt || "—"} · {info.metric_name || "异常信号"}
                  </span>
                  <Badge variant={info.level === "rule" ? "default" : "warning"}>
                    {info.level === "rule" ? "规则层" : "统计层"}
                  </Badge>
                </div>
                <p className="mt-1 text-muted-foreground">
                  {info.metric_name || "指标"} {fmtValue(info.value, item.unit)}，
                  {fmtChange(info.change_pct)}
                  {info.baseline_dt ? `（对比 ${info.baseline_dt}）` : ""}
                </p>
                {info.method && (
                  <p className="mt-1 text-[11px] text-muted-foreground">判定：{info.method}</p>
                )}
                {rows.length > 0 && (
                  <p className="mt-1 text-[11px] text-muted-foreground">
                    归因（{dimLabel || "维度"}）：
                    {rows
                      .slice(0, 3)
                      .map((row) => `${String(row.dim_value ?? "—")}（${fmtValue(row.value, item.unit)}）`)
                      .join("；")}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}

      {done.chart?.chart_type && done.chart.chart_type !== "none" && (
        <div className="rounded-xl border border-border/70 bg-muted/20 p-3">
          <AnswerChart done={done} />
          {hasTable && (
            <details className="mt-2">
              <summary className="cursor-pointer text-[11px] text-muted-foreground hover:text-foreground">
                查看数据表（{done.row_count || done.rows?.length || 0} 行）
              </summary>
              <div className="mt-2">
                <ResultTable rows={done.rows || []} columns={done.columns} unit={unit} />
              </div>
            </details>
          )}
        </div>
      )}

      {(!done.chart || done.chart.chart_type === "none") && hasTable && (
        <ResultTable rows={done.rows || []} columns={done.columns} unit={unit} />
      )}

      {Boolean(done.forecast) && !done.chart?.chart_type && (
        <div className="rounded-xl border border-border/70 bg-muted/20 p-3 text-xs text-muted-foreground">
          预测区间与回测指标已写入结论；可按需展开 SQL 核对。
        </div>
      )}

      {issues.length > 0 && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
          <p className="mb-1.5 flex items-center gap-1.5 text-xs font-medium text-amber-700 dark:text-amber-400">
            <AlertTriangle className="h-3.5 w-3.5" />
            自检提示
          </p>
          <ul className="space-y-1 text-[12px] text-muted-foreground">
            {issues.map((issue, index) => (
              <li key={index} className="flex gap-2">
                <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-amber-500" />
                {issue.message}
              </li>
            ))}
          </ul>
        </div>
      )}

      {done.critic?.ok && !issues.length && (
        <p className="flex items-center gap-1.5 text-[11px] text-emerald-600 dark:text-emerald-400">
          <ShieldCheck className="h-3.5 w-3.5" />
          自检通过 · {done.critic.summary || "数值在合理区间"}
        </p>
      )}

      {done.errors?.length ? (
        <ul className="space-y-1">
          {done.errors.map((error, index) => (
            <li key={index} className="flex gap-2 text-[12px] text-amber-700 dark:text-amber-400">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              {error}
            </li>
          ))}
        </ul>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-3">
        <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
          {done.row_count !== undefined && <span>{done.row_count} 行</span>}
          {done.trace_id && <span className="font-mono">trace {done.trace_id}</span>}
          {done.today && <span>数据截止 {done.today}</span>}
        </div>
        <div className="flex items-center gap-2">
          {done.sql ? (
            <Button variant="outline" size="sm" onClick={onSql} className="h-7 text-[11px]">
              查看 SQL 溯源
            </Button>
          ) : (
            <Badge variant="outline" className="gap-1 text-[10px]">
              <ShieldCheck className="h-3 w-3" />
              数值经语义层校验
            </Badge>
          )}
        </div>
      </div>
    </div>
  );
}
