import { useEffect, useState, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { PageFallback } from "@/components/page-fallback";
import { api } from "@/lib/api";
import type { Session } from "@/types";

/** 路由守卫：开启鉴权且未登录时跳登录页，登录后回到原地址。 */
export function RequireSession({ children }: { children: ReactNode }) {
  const location = useLocation();
  const [session, setSession] = useState<Session | null | undefined>(undefined);

  useEffect(() => {
    const controller = new AbortController();
    api
      .session(controller.signal)
      .then(setSession)
      .catch((error: Error) => {
        // 服务不可达时放行，让页面自己报错，避免卡在无限跳转
        if (error.name !== "AbortError") setSession(null);
      });
    return () => controller.abort();
  }, []);

  if (session === undefined) return <PageFallback />;
  if (session?.auth && !session.authenticated) {
    const next = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  return <>{children}</>;
}
