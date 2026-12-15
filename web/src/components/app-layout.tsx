import { Outlet, useLocation } from "react-router-dom";
import { Suspense, useEffect } from "react";

import { PageFallback } from "@/components/page-fallback";
import { SiteHeader } from "@/components/site-header";

export function AppLayout() {
  const location = useLocation();

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [location.pathname]);

  return (
    <div className="relative flex min-h-screen flex-col overflow-x-hidden">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[420px] bg-[radial-gradient(ellipse_60%_60%_at_50%_-10%,hsl(var(--primary)/0.16),transparent_70%)]" />
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[520px] grid-mask opacity-60" />
      <SiteHeader />
      <main className="relative mx-auto w-full max-w-7xl flex-1 px-4 pb-16 pt-6 sm:px-6">
        <Suspense fallback={<PageFallback />}>
          <Outlet />
        </Suspense>
      </main>
      <footer className="relative border-t border-border/60 py-5 text-center text-[11px] text-muted-foreground">
        数据来自本地数据湖 · 回答附 SQL 溯源与自检结论 · 仿真数据仅用于演示
      </footer>
    </div>
  );
}
