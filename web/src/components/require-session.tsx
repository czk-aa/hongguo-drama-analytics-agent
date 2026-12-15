import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { PageFallback } from "@/components/page-fallback";
import { useSession } from "@/components/session-provider";

/** 路由守卫：开启鉴权且未登录时跳登录页，登录后回到原地址。 */
export function RequireSession({ children }: { children: ReactNode }) {
  const location = useLocation();
  const { session, loading } = useSession();

  if (loading) return <PageFallback />;
  if (session?.auth && !session.authenticated) {
    const next = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  return <>{children}</>;
}
