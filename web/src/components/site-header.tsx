import { Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink } from "react-router-dom";

import { useTheme } from "@/components/theme-provider";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { Health } from "@/types";

const navItems = [
  { to: "/", label: "对话工作台", end: true },
  { to: "/dashboards", label: "主题看板", end: false },
];

export function SiteHeader() {
  const { resolved, toggle } = useTheme();
  const [health, setHealth] = useState<Health | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api
      .health(controller.signal)
      .then(setHealth)
      .catch(() => setFailed(true));
    return () => controller.abort();
  }, []);

  const meta = failed
    ? "服务连接失败"
    : health
      ? `数据截止 ${health.today} · ${health.metric_count} 个指标 · ${health.llm ? "模型已接入" : "未配置模型"}`
      : "连接中…";

  return (
    <header className="sticky top-0 z-40 border-b border-border/70 bg-background/80 backdrop-blur-xl">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-3 px-4 py-3 sm:px-6">
        <Link to="/" className="flex items-center gap-2.5 text-sm font-semibold tracking-tight">
          <span className="relative flex h-2.5 w-2.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-primary/50" />
            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-primary" />
          </span>
          红果短剧 · 数据分析平台
        </Link>

        <nav className="no-scrollbar order-3 flex w-full items-center gap-1 overflow-x-auto sm:order-none sm:w-auto">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  "rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors",
                  isActive
                    ? "bg-primary/10 text-primary"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )
              }
            >
              {item.label}
            </NavLink>
          ))}
          <Link
            to="/dashboards#prediction"
            className="rounded-full px-3.5 py-1.5 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            新剧预测
          </Link>
        </nav>

        <div className="ml-auto flex items-center gap-3">
          <span className="hidden text-[11px] text-muted-foreground md:inline">{meta}</span>
          <Button
            variant="outline"
            size="icon"
            onClick={toggle}
            aria-label={resolved === "dark" ? "切换到浅色模式" : "切换到深色模式"}
            className="h-8 w-8 rounded-full bg-card/60"
          >
            {resolved === "dark" ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
          </Button>
        </div>

        <span className="w-full text-[11px] text-muted-foreground md:hidden">{meta}</span>
      </div>
    </header>
  );
}
