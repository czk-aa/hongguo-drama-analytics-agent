import {
  ArrowRight,
  Eye,
  EyeOff,
  KeyRound,
  LineChart,
  Loader2,
  Lock,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { useTheme } from "@/components/theme-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Session } from "@/types";

/** 只接受站内相对路径，避免开放重定向。 */
function safeNext(value: string | null): string {
  if (!value || !value.startsWith("/") || value.startsWith("//")) return "/";
  return value;
}

const HIGHLIGHTS = [
  { icon: KeyRound, title: "令牌登录", desc: "部署方通过 API_KEYS 下发令牌，登录后写入 HttpOnly Cookie" },
  { icon: ShieldCheck, title: "角色与行级隔离", desc: "只读 / 分析师 / 管理员，渠道令牌只能看自己渠道" },
  { icon: LineChart, title: "同一套口径", desc: "42 个指标与 6 个看板共用语义层，回答附 SQL 溯源" },
];

export function LoginPage() {
  const { resolved, toggle } = useTheme();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const next = safeNext(searchParams.get("next"));

  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [token, setToken] = useState("");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api
      .session(controller.signal)
      .then(setSession)
      .catch((err: Error) => {
        if (err.name !== "AbortError") setSession(null);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (session?.auth && session.authenticated) navigate(next, { replace: true });
  }, [session, next, navigate]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!token.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.login(token.trim());
      if (!result.authenticated) throw new Error("令牌无效，请检查后重试");
      navigate(next, { replace: true });
    } catch (err) {
      setError((err as Error).message || "登录失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-10">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_60%_60%_at_50%_-10%,hsl(var(--primary)/0.18),transparent_70%)]" />
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[520px] grid-mask opacity-60" />

      <div className="absolute right-4 top-4">
        <Button
          variant="outline"
          size="icon"
          onClick={toggle}
          aria-label={resolved === "dark" ? "切换到浅色模式" : "切换到深色模式"}
          className="h-9 w-9 rounded-full bg-card/60"
        >
          {resolved === "dark" ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
        </Button>
      </div>

      <div className="relative grid w-full max-w-5xl gap-8 lg:grid-cols-[1.05fr_0.95fr] lg:items-center">
        <section className="space-y-6">
          <div className="flex items-center gap-2.5 text-sm font-semibold tracking-tight">
            <span className="relative flex h-2.5 w-2.5">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-primary/50" />
              <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-primary" />
            </span>
            红果短剧 · 数据分析平台
          </div>

          <div className="space-y-3">
            <Badge variant="outline" className="border-primary/25 bg-primary/5 text-primary">
              <Sparkles className="h-3 w-3" />
              42 个核心指标 · 6 个主题看板
            </Badge>
            <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">
              登录后开始
              <br />
              可审计的取数分析
            </h1>
            <p className="max-w-xl text-sm leading-7 text-muted-foreground">
              自然语言取数、口径问答、异常归因、趋势与爆款预测，所有数字来自同一套指标语义层，点开即可看 SQL。
            </p>
          </div>

          <ul className="space-y-3">
            {HIGHLIGHTS.map(({ icon: Icon, title, desc }) => (
              <li key={title} className="flex gap-3">
                <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-primary/20 bg-primary/5 text-primary">
                  <Icon className="h-4 w-4" />
                </span>
                <span className="space-y-0.5">
                  <span className="block text-[13px] font-medium">{title}</span>
                  <span className="block text-[11px] leading-relaxed text-muted-foreground">{desc}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>

        <Card className="glass-panel card-glow rounded-3xl border-border/70 p-6 sm:p-8">
          <div className="mb-5 space-y-1">
            <h2 className="text-lg font-semibold">访问令牌登录</h2>
            <p className="text-xs leading-relaxed text-muted-foreground">
              令牌由部署方配置，登录后写入 HttpOnly Cookie，前端不保存明文，之后访问看板与问答都会自动带上。
            </p>
          </div>

          {session === undefined ? (
            <div className="space-y-3">
              <Skeleton className="h-11 w-full rounded-xl" />
              <Skeleton className="h-11 w-full rounded-xl" />
            </div>
          ) : session && !session.auth ? (
            <div className="space-y-4">
              <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 px-3.5 py-3 text-xs leading-relaxed text-emerald-700 dark:text-emerald-300">
                当前为演示模式（未配置 API_KEYS），本机访问无需登录，直接进入即可。
              </div>
              <Button
                variant="gradient"
                onClick={() => navigate(next, { replace: true })}
                className="h-11 w-full gap-2"
              >
                进入工作台
                <ArrowRight className="h-4 w-4" />
              </Button>
            </div>
          ) : (
            <form onSubmit={submit} className="space-y-4">
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-muted-foreground">访问令牌</span>
                <span className="relative block">
                  <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <input
                    type={visible ? "text" : "password"}
                    value={token}
                    onChange={(event) => setToken(event.target.value)}
                    autoFocus
                    autoComplete="off"
                    spellCheck={false}
                    aria-label="访问令牌"
                    placeholder="tok-xxxxxxxx"
                    className="h-11 w-full rounded-xl border border-border/80 bg-card/80 pl-9 pr-10 text-sm text-foreground outline-none transition-shadow placeholder:text-muted-foreground focus:border-primary/50 focus:shadow-[0_0_0_3px_hsl(var(--ring)/0.12)]"
                  />
                  <button
                    type="button"
                    onClick={() => setVisible((value) => !value)}
                    aria-label={visible ? "隐藏令牌" : "显示令牌"}
                    className="absolute right-2 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                  >
                    {visible ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </span>
              </label>

              {error && (
                <p
                  role="alert"
                  className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
                >
                  {error}
                </p>
              )}

              <Button
                type="submit"
                variant="gradient"
                disabled={busy || !token.trim()}
                className="h-11 w-full gap-2"
              >
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowRight className="h-4 w-4" />}
                登录
              </Button>

              <p className="text-center text-[11px] leading-relaxed text-muted-foreground">
                角色分只读 / 分析师 / 管理员，可用能力由部署方的 API_KEYS 决定
              </p>
            </form>
          )}
        </Card>
      </div>
    </div>
  );
}
