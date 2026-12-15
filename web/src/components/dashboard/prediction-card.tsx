import { BadgeCheck, Sparkles } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { fmtValue } from "@/lib/format";
import type { Prediction } from "@/types";

function pct(value: unknown) {
  const num = Number(value);
  return Number.isFinite(num) ? `${(num * 100).toFixed(1)}%` : "—";
}

export function PredictionCard({ prediction }: { prediction: Prediction }) {
  if (!prediction?.available) {
    return (
      <Card className="border-border/70 bg-card/70 p-5 text-sm text-muted-foreground">
        {prediction?.title || "新剧预测"}暂不可用：{prediction?.reason || "训练样本不足"}
      </Card>
    );
  }

  const model = (prediction.model || {}) as Record<string, unknown>;
  const verified = (prediction.verified || {}) as Record<string, unknown>;
  const chips = [
    model.auc !== undefined && `5 折 AUC ${Number(model.auc).toFixed(4)}`,
    model.ap !== undefined && `AP ${Number(model.ap).toFixed(4)}`,
    model.precision_at_k !== undefined && `Top10% 命中率 ${pct(model.precision_at_k)}`,
    model.baseline_precision !== undefined && `规则基线 ${pct(model.baseline_precision)}`,
    model.threshold !== undefined &&
      `爆款阈值 ${Math.round(Number(model.threshold)).toLocaleString("zh-CN")} 次播放`,
    model.train_rows !== undefined && `训练 ${model.train_rows} 部 / 正样本 ${model.train_positives}`,
  ].filter(Boolean) as string[];

  return (
    <Card className="border-border/70 bg-card/80 p-5 shadow-none">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Sparkles className="h-4 w-4 text-primary" />
            {prediction.title || "新剧预测榜"}
          </h3>
          <p className="text-[11px] text-muted-foreground">
            候选 {prediction.candidates ?? 0} 部 · 预测窗口与区间选择器无关
          </p>
        </div>
        {prediction.window && (
          <Badge variant="outline">
            {prediction.window.start} ~ {prediction.window.end}
          </Badge>
        )}
      </div>

      <div className="mb-3 flex flex-wrap gap-1.5">
        {chips.map((chip) => (
          <Badge key={chip} variant="secondary" className="bg-muted/60 text-[10px]">
            {chip}
          </Badge>
        ))}
      </div>

      <div className="mb-3 space-y-1 text-[11px] leading-relaxed text-muted-foreground">
        {prediction.window && (
          <p>
            观察窗口 {prediction.window.start} ~ {prediction.window.end}（近{" "}
            {prediction.window.days} 天新进入观察期的剧
            {prediction.censored_cut ? `，已剔除存量剧 ${prediction.censored_cut} 部` : ""}）
          </p>
        )}
        {verified.n ? (
          <p className="flex items-center gap-1.5">
            <BadgeCheck className="h-3 w-3 text-emerald-500" />
            已验证 {String(verified.n)} 部：预测 Top{String(verified.top_k)} 命中{" "}
            {String(verified.hits)} 部（{pct(verified.precision)}），全量爆款率{" "}
            {pct(verified.base_rate)}。{String(verified.note || "")}
          </p>
        ) : (
          <p>候选剧集都还没走完标签窗口，预测结果待验证。</p>
        )}
      </div>

      <div className="overflow-hidden rounded-xl border border-border/70">
        <Table>
          <TableHeader>
            <TableRow className="bg-muted/30 hover:bg-muted/30">
              {["剧集", "题材", "上线日", "预测概率", "实际结果", "标签期播放"].map((label) => (
                <TableHead key={label}>{label}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {(prediction.rows || []).map((row, index) => (
              <TableRow key={`${row.drama_id || index}`}>
                <TableCell className="font-medium">{String(row.drama_name || row.drama_id || "—")}</TableCell>
                <TableCell>{String(row.genre || "—")}</TableCell>
                <TableCell>{String(row.first_dt || "—")}</TableCell>
                <TableCell className="font-semibold text-primary">
                  {row.probability_display || fmtValue(row.probability, "ratio")}
                </TableCell>
                <TableCell>
                  <Badge
                    variant={
                      row.actual_known ? (row.actual_hit ? "success" : "secondary") : "warning"
                    }
                  >
                    {row.actual_display || "待验证"}
                  </Badge>
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {row.actual_known ? fmtValue(row.actual_play, "cnt") : "—"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      {typeof model.caveat === "string" && (
        <p className="mt-3 text-[11px] leading-relaxed text-muted-foreground">{model.caveat}</p>
      )}
    </Card>
  );
}
