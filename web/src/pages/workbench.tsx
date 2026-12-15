import {
  AlertTriangle,
  BarChart3,
  BookOpen,
  Loader2,
  PieChart,
  Send,
  Sparkles,
  TrendingUp,
  Trophy,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, lazy, Suspense } from "react";
import { useSearchParams } from "react-router-dom";

import { AnimatedGradientText } from "@/components/magic/animated-gradient-text";
import { BlurFade } from "@/components/magic/blur-fade";
import { AnswerFallback } from "@/components/page-fallback";
import { useSession } from "@/components/session-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { StageChips } from "@/components/workbench/stage-chips";
import { askStream } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { SqlEntry } from "@/components/sql-sheet";
import type { AskDone, ChatMessage, StageEvent } from "@/types";

const AnswerView = lazy(() =>
  import("@/components/workbench/answer-view").then((module) => ({
    default: module.AnswerView,
  })),
);

const SqlSheet = lazy(() =>
  import("@/components/sql-sheet").then((module) => ({ default: module.SqlSheet })),
);

const DEMO_SCRIPT = [
  {
    icon: BarChart3,
    text: "最近7天各渠道的完播率",
    expect: "5 个渠道横向柱图 + 口径与 SQL",
  },
  {
    icon: PieChart,
    text: "为什么12月6日付费率跌了",
    expect: "定位 12-06 异常，给出渠道 Top3 贡献",
  },
  {
    icon: TrendingUp,
    text: "预测下周的日活",
    expect: "7 天点预测 + 80% 区间 + 回测 MAPE",
  },
  {
    icon: Trophy,
    text: "找出最近7天播放量最高的5部剧",
    expect: "Top5 榜单 + 完整 SQL",
  },
  {
    icon: BookOpen,
    text: "完播率的统计口径是什么",
    expect: "指标字典回答，不调用模型记忆",
  },
  {
    icon: AlertTriangle,
    text: "预测下个月的投放ROI",
    expect: "能力边界：明确拒答，不编数字",
  },
];

const CAPABILITIES = ["指标查询", "口径问答", "异常归因", "趋势预测", "爆款预测", "自动报告"];

function newId() {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random()}`;
}

export function WorkbenchPage() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [sql, setSql] = useState<{ title: string; entries: SqlEntry[] } | null>(null);
  const [searchParams] = useSearchParams();
  const { session } = useSession();
  // 只读角色只能看看板/报告，提问需要 analyst
  const readOnly = Boolean(session?.auth && session.role === "viewer");

  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const askedRef = useRef(false);

  const updateAssistant = useCallback((id: string, updater: (message: ChatMessage) => ChatMessage) => {
    setMessages((prev) => prev.map((message) => (message.id === id ? updater(message) : message)));
  }, []);

  const submit = useCallback(
    async (raw: string) => {
      const question = raw.trim();
      if (!question || busy || readOnly) return;
      const controller = new AbortController();
      abortRef.current = controller;
      const userId = newId();
      const assistantId = newId();
      const startedAt = performance.now();

      setMessages((prev) => [
        ...prev,
        { id: userId, role: "user", question, stages: [] },
        {
          id: assistantId,
          role: "assistant",
          question,
          stages: [],
          startedAt,
        },
      ]);
      setInput("");
      setBusy(true);
      if (textareaRef.current) textareaRef.current.style.height = "auto";

      try {
        await askStream(
          question,
          {
            onStage: (stage: StageEvent) => {
              updateAssistant(assistantId, (message) => {
                const stages = [...message.stages];
                const index = stages.findIndex((item) => item.node === stage.node);
                if (index >= 0) stages[index] = stage;
                else stages.push(stage);
                return { ...message, stages };
              });
            },
            onDone: (done: AskDone) => {
              updateAssistant(assistantId, (message) => ({
                ...message,
                done,
                elapsed: (performance.now() - startedAt) / 1000,
              }));
            },
            onError: (message) => {
              updateAssistant(assistantId, (item) => ({ ...item, error: message }));
            },
          },
          controller.signal,
        );
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          updateAssistant(assistantId, (item) => ({
            ...item,
            error: (error as Error).message || "请求失败",
          }));
        }
      } finally {
        setBusy(false);
        abortRef.current = null;
        textareaRef.current?.focus();
      }
    },
    [busy, readOnly, updateAssistant],
  );

  useEffect(() => {
    if (askedRef.current) return;
    const preset = searchParams.get("q");
    if (!preset) return;
    askedRef.current = true;
    void submit(preset);
  }, [searchParams, submit]);

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const autoGrow = () => {
    const node = textareaRef.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = `${Math.min(node.scrollHeight, 152)}px`;
  };

  const openSql = (done: AskDone) => {
    if (!done.sql) return;
    setSql({
      title: `${done.metric_name || "查询结果"} · SQL 溯源`,
      entries: [{ label: `指标 SQL · ${done.row_count ?? 0} 行`, sql: done.sql }],
    });
  };

  return (
    <div className="mx-auto max-w-4xl pb-48">
      {messages.length === 0 && (
        <BlurFade>
          <section className="glass-panel card-glow relative overflow-hidden rounded-3xl p-6 sm:p-10">
            <div className="pointer-events-none absolute -right-24 -top-24 h-64 w-64 rounded-full bg-primary/20 blur-3xl" />
            <div className="pointer-events-none absolute -bottom-28 left-1/3 h-56 w-56 rounded-full bg-amber-400/15 blur-3xl" />
            <div className="relative space-y-5">
              <Badge variant="outline" className="border-primary/25 bg-primary/5 text-primary">
                <Sparkles className="h-3 w-3" />
                42 个核心指标 · 语义层兜底
              </Badge>
              <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-5xl">
                用一句话取数，
                <br className="hidden sm:block" />
                <AnimatedGradientText>口径由语义层兜底</AnimatedGradientText>
              </h1>
              <p className="max-w-2xl text-sm leading-7 text-muted-foreground">
                问答走指标字典，不靠模型猜 SQL；每次回答都带图表、SQL 与自检结论。异常归因、趋势预测和爆款预测也可在同一入口完成。
              </p>
              <div className="flex flex-wrap gap-2">
                {CAPABILITIES.map((item) => (
                  <Badge key={item} variant="secondary" className="bg-card/70">
                    {item}
                  </Badge>
                ))}
              </div>
              <div className="space-y-2">
                <p className="text-xs text-muted-foreground">
                  演示脚本 · 按顺序点一遍就是完整链路
                </p>
                {readOnly && (
                  <p className="rounded-lg border border-border/70 bg-muted/30 px-3 py-2 text-[11px] leading-relaxed text-muted-foreground">
                    当前令牌是只读角色：可以在「主题看板」查看指标与报告，提问需要分析师令牌。
                  </p>
                )}
                <div className="grid gap-2 sm:grid-cols-2">
                  {DEMO_SCRIPT.map(({ icon: Icon, text, expect }, index) => (
                    <BlurFade key={text} delay={0.04 * index} y={8}>
                      <Button
                        variant="outline"
                        onClick={() => void submit(text)}
                        disabled={readOnly}
                        className="h-auto w-full items-start justify-start gap-2.5 rounded-xl bg-card/60 px-3.5 py-2.5 text-left font-normal hover:border-primary/50 hover:bg-primary/5 hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-border/70 bg-muted/40 text-[10px] font-medium text-muted-foreground">
                          {index + 1}
                        </span>
                        <span className="min-w-0 space-y-0.5 text-left">
                          <span className="flex items-center gap-1.5 text-[13px] text-foreground">
                            <Icon className="h-3.5 w-3.5 shrink-0 text-primary" />
                            <span className="truncate">{text}</span>
                          </span>
                          <span className="block truncate text-[11px] text-muted-foreground">
                            {expect}
                          </span>
                        </span>
                      </Button>
                    </BlurFade>
                  ))}
                </div>
              </div>
            </div>
          </section>
        </BlurFade>
      )}

      <div className="mt-6 space-y-5">
        {messages.map((message) => {
          if (message.role === "user") {
            return (
              <div key={message.id} className="flex justify-end">
                <div className="max-w-[86%] rounded-2xl rounded-br-md bg-primary px-4 py-3 text-sm text-primary-foreground shadow-[0_12px_30px_-16px_hsl(var(--primary)/0.8)]">
                  {message.question}
                </div>
              </div>
            );
          }

          const done = message.done;
          const loading = !done && !message.error;
          return (
            <Card
              key={message.id}
              className="glass-panel card-glow overflow-hidden rounded-2xl border-border/70 p-4 sm:p-5"
            >
              <StageChips stages={message.stages} busy={busy} done={Boolean(done)} />
              {done ? (
                <Suspense fallback={<AnswerFallback />}>
                  <AnswerView done={done} elapsed={message.elapsed} onSql={() => openSql(done)} />
                </Suspense>
              ) : message.error ? (
                <div className="space-y-3">
                  <p className="text-sm text-destructive">分析失败：{message.error}</p>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void submit(message.question || "")}
                  >
                    重新提问
                  </Button>
                </div>
              ) : (
                <div className="space-y-3">
                  <p className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    正在路由与取数…
                  </p>
                  <Skeleton className="h-3 w-2/3" />
                  <Skeleton className="h-3 w-5/6" />
                  <Skeleton className="h-28 w-full rounded-xl" />
                </div>
              )}
            </Card>
          );
        })}
        <div ref={bottomRef} />
      </div>

      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-border/70 bg-background/80 backdrop-blur-xl">
        <div className="mx-auto max-w-4xl px-4 py-3 sm:px-6">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submit(input);
            }}
            className="flex items-end gap-2 rounded-2xl border border-border/80 bg-card/90 p-2 shadow-[0_-8px_40px_-24px_hsl(220_20%_10%/0.5)] transition-shadow focus-within:border-primary/50 focus-within:shadow-[0_0_0_3px_hsl(var(--ring)/0.12)]"
          >
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(event) => {
                setInput(event.target.value);
                autoGrow();
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void submit(input);
                }
              }}
              rows={1}
              maxLength={500}
              disabled={readOnly}
              aria-label="输入问题"
              placeholder={
                readOnly ? "只读角色不可提问，请切到「主题看板」" : "问点什么，比如：最近7天各渠道的完播率"
              }
              className="max-h-[152px] min-h-[44px] flex-1 resize-none bg-transparent px-3 py-2.5 text-sm leading-6 text-foreground outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-60"
            />
            <Button
              type="submit"
              variant="gradient"
              disabled={busy || readOnly || !input.trim()}
              className={cn("h-11 shrink-0 px-5", busy && "opacity-80")}
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
              提问
            </Button>
          </form>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
            <span>
              <kbd className="rounded border border-border bg-muted px-1">Enter</kbd> 发送 ·{" "}
              <kbd className="rounded border border-border bg-muted px-1">Shift</kbd>+
              <kbd className="rounded border border-border bg-muted px-1">Enter</kbd> 换行
            </span>
            <span>数据来自本地数据湖 · 回答附 SQL 溯源与自检结论</span>
          </div>
        </div>
      </div>

      {sql && (
        <Suspense fallback={null}>
          <SqlSheet
            open
            onOpenChange={(open) => !open && setSql(null)}
            title={sql.title}
            entries={sql.entries}
          />
        </Suspense>
      )}
    </div>
  );
}
