import { Download, RefreshCw, TriangleAlert } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { AlertList } from "@/components/dashboard/alert-list";
import { DashboardSkeleton } from "@/components/dashboard/dashboard-skeleton";
import { DataTableCard } from "@/components/dashboard/data-table-card";
import { KpiCard } from "@/components/dashboard/kpi-card";
import { PredictionCard } from "@/components/dashboard/prediction-card";
import { TrendCard } from "@/components/dashboard/trend-card";
import { useSession } from "@/components/session-provider";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import type { SqlEntry } from "@/components/sql-sheet";
import type { DashboardData, DashboardIndex, DashTable, Kpi, Trend } from "@/types";

const SqlSheet = lazy(() =>
  import("@/components/sql-sheet").then((module) => ({ default: module.SqlSheet })),
);

interface SqlView {
  title: string;
  description?: string;
  entries: SqlEntry[];
}

export function DashboardsPage() {
  const location = useLocation();
  const navigate = useNavigate();

  const [dashboards, setDashboards] = useState<DashboardIndex[]>([]);
  const [indexError, setIndexError] = useState<string | null>(null);
  const [key, setKey] = useState("");
  const [days, setDays] = useState(7);
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(false);
  const [skeleton, setSkeleton] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);
  const [sqlView, setSqlView] = useState<SqlView | null>(null);
  const lastKeyRef = useRef("");
  const { session } = useSession();
  // 渠道令牌看不了全站预测，直接把这页从 tabs 与深链里摘掉
  const scoped = Boolean(session?.scoped);
  const visibleDashboards = useMemo(
    () => (scoped ? dashboards.filter((item) => item.key !== "prediction") : dashboards),
    [dashboards, scoped],
  );
  const activeKey = visibleDashboards.some((item) => item.key === key)
    ? key
    : visibleDashboards[0]?.key || "";

  useEffect(() => {
    const controller = new AbortController();
    api
      .dashboards(controller.signal)
      .then((list) => {
        setDashboards(list);
        const hash = window.location.hash.replace("#", "");
        const initial = list.some((item) => item.key === hash) ? hash : list[0]?.key || "";
        setKey(initial);
      })
      .catch((err: Error) => {
        if (err.name !== "AbortError") setIndexError(err.message);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const hash = location.hash.replace("#", "");
    if (!hash) return;
    if (visibleDashboards.some((item) => item.key === hash) && hash !== key) {
      setKey(hash);
    }
  }, [location.hash, visibleDashboards, key]);

  useEffect(() => {
    if (!activeKey) return;
    const controller = new AbortController();
    const changed = lastKeyRef.current !== activeKey;
    if (changed) {
      setData(null);
      setSkeleton(true);
    }
    setLoading(true);
    setError(null);
    api
      .dashboard(activeKey, days, controller.signal)
      .then((payload) => {
        setData(payload);
        lastKeyRef.current = activeKey;
      })
      .catch((err: Error) => {
        if (err.name !== "AbortError") setError(err.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
          setSkeleton(false);
        }
      });
    return () => controller.abort();
  }, [activeKey, days, refreshToken]);

  const changeKey = (next: string) => {
    if (next === activeKey) return;
    setKey(next);
    navigate({ pathname: "/dashboards", hash: next }, { replace: true });
  };

  const openKpiSql = (kpi: Kpi) => {
    setSqlView({
      title: `${kpi.name} · ${kpi.metric_id}`,
      description: kpi.footnote,
      entries: [{ label: "指标 SQL", sql: kpi.sql }],
    });
  };

  const openTrendSql = (trend: Trend) => {
    setSqlView({
      title: `${trend.title} · ${trend.metric_id}`,
      description: trend.footnote,
      entries: [{ label: "趋势 SQL", sql: trend.sql }],
    });
  };

  const openTableSql = (table: DashTable) => {
    setSqlView({
      title: `${table.title} · SQL 溯源`,
      description: `按 ${table.dim_label} 拆分，共 ${table.sqls.length} 条指标 SQL`,
      entries: table.sqls.map((sql, index) => ({
        label: table.columns[index]?.label || table.footnotes[index] || `SQL ${index + 1}`,
        sql,
      })),
    });
  };

  const activeDashboard = visibleDashboards.find((item) => item.key === activeKey);

  return (
    <div className="space-y-6">
      {loading && (
        <div className="fixed inset-x-0 top-0 z-[60] h-[3px] overflow-hidden bg-primary/10">
          <div className="h-full w-1/3 animate-[loading-slide_1.1s_ease-in-out_infinite] bg-primary" />
        </div>
      )}

      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-semibold tracking-tight">
            {data?.title || activeDashboard?.title || "主题看板"}
          </h1>
          <p className="text-xs text-muted-foreground">
            {data?.subtitle || activeDashboard?.subtitle || "全站指标、趋势与异常，一屏完成复盘。"}
          </p>
          {data && (
            <p className="text-[11px] text-muted-foreground">
              {data.start} ~ {data.end}（{data.days} 天）
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex h-8 items-center gap-2 rounded-lg border border-border/80 bg-card px-2.5 text-xs text-muted-foreground">
            区间
            <select
              aria-label="统计区间"
              value={days}
              onChange={(event) => setDays(Number(event.target.value))}
              className="bg-transparent text-xs text-foreground outline-none"
            >
              <option value={7}>最近 7 天</option>
              <option value={14}>最近 14 天</option>
              <option value={30}>最近 30 天</option>
            </select>
          </label>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setRefreshToken((value) => value + 1)}
            disabled={loading}
            className="h-8 gap-1.5 bg-card text-xs"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            刷新
          </Button>
          {!scoped && (
            <Button asChild variant="outline" size="sm" className="h-8 gap-1.5 bg-card text-xs">
              <a href={api.reportUrl(days)} download>
                <Download className="h-3 w-3" />
                导出报告
              </a>
            </Button>
          )}
        </div>
      </div>

      {indexError ? (
        <Card className="border-destructive/30 bg-destructive/5 p-6 text-sm text-destructive">
          看板列表加载失败：{indexError}
        </Card>
      ) : (
        <>
          {visibleDashboards.length > 0 && (
            <Tabs value={activeKey} onValueChange={changeKey}>
              <TabsList aria-label="切换主题看板">
                {visibleDashboards.map((item) => (
                  <TabsTrigger key={item.key} value={item.key}>
                    {item.title}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
          )}

          {error && data && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-xs text-destructive">
              <span>刷新失败：{error}（当前展示上一次数据）</span>
              <Button variant="outline" size="sm" onClick={() => setRefreshToken((value) => value + 1)}>
                重试
              </Button>
            </div>
          )}

          {skeleton ? (
            <DashboardSkeleton />
          ) : error && !data ? (
            <Card className="flex flex-col items-start gap-3 border-destructive/30 bg-destructive/5 p-6">
              <p className="flex items-center gap-2 text-sm text-destructive">
                <TriangleAlert className="h-4 w-4" />
                看板加载失败：{error}
              </p>
              <Button variant="outline" size="sm" onClick={() => setRefreshToken((value) => value + 1)}>
                重试
              </Button>
            </Card>
          ) : data ? (
            <div className="space-y-7">
              <AlertList alerts={data.alerts} />

              {data.kpis.length > 0 && (
                <section className="space-y-3">
                  <SectionTitle title="核心指标" hint={`${data.kpis.length} 个`} />
                  <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    {data.kpis.map((kpi) => (
                      <KpiCard key={kpi.metric_id} kpi={kpi} onSql={() => openKpiSql(kpi)} />
                    ))}
                  </div>
                </section>
              )}

              {data.trends.length > 0 && (
                <section className="space-y-3">
                  <SectionTitle title="趋势" hint="点击 SQL 可核对口径" />
                  <div className="grid gap-3 xl:grid-cols-2">
                    {data.trends.map((trend) => (
                      <TrendCard
                        key={`${trend.metric_id}-${trend.title}`}
                        trend={trend}
                        onSql={() => openTrendSql(trend)}
                      />
                    ))}
                  </div>
                </section>
              )}

              {data.tables.length > 0 && (
                <section className="space-y-3">
                  <SectionTitle title="拆解" hint="Top 维度贡献" />
                  <div className="grid gap-3">
                    {data.tables.map((table) => (
                      <DataTableCard
                        key={table.title}
                        table={table}
                        onSql={() => openTableSql(table)}
                      />
                    ))}
                  </div>
                </section>
              )}

              {data.prediction ? (
                <section className="space-y-3">
                  <SectionTitle title="预测" hint="上线后 3 天预测未来一周爆款概率" />
                  <PredictionCard prediction={data.prediction} />
                </section>
              ) : activeKey === "prediction" ? (
                <Card className="border-border/70 bg-card/70 p-5 text-sm text-muted-foreground">
                  预测数据暂不可用，请先执行 `make predict` 生成模型。
                </Card>
              ) : null}
            </div>
          ) : null}
        </>
      )}

      {sqlView && (
        <Suspense fallback={null}>
          <SqlSheet
            open
            onOpenChange={(open) => !open && setSqlView(null)}
            title={sqlView.title}
            description={sqlView.description}
            entries={sqlView.entries}
          />
        </Suspense>
      )}
    </div>
  );
}

function SectionTitle({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="flex items-center gap-2">
      <span className="h-3.5 w-1 rounded-full bg-primary" />
      <h2 className="text-sm font-semibold">{title}</h2>
      {hint && <span className="text-[11px] text-muted-foreground">{hint}</span>}
    </div>
  );
}
