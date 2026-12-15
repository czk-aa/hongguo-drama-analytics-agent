import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import { AppLayout } from "@/components/app-layout";
import { PageFallback } from "@/components/page-fallback";
import { RequireSession } from "@/components/require-session";
import { SessionProvider } from "@/components/session-provider";
import { ThemeProvider } from "@/components/theme-provider";

const WorkbenchPage = lazy(() =>
  import("@/pages/workbench").then((module) => ({ default: module.WorkbenchPage })),
);
const DashboardsPage = lazy(() =>
  import("@/pages/dashboards").then((module) => ({ default: module.DashboardsPage })),
);
const LoginPage = lazy(() =>
  import("@/pages/login").then((module) => ({ default: module.LoginPage })),
);

export default function App() {
  return (
    <ThemeProvider>
      <SessionProvider>
        <BrowserRouter basename="/app">
          <Routes>
            <Route
              path="login"
              element={
                <Suspense fallback={<PageFallback />}>
                  <LoginPage />
                </Suspense>
              }
            />
            <Route
              element={
                <RequireSession>
                  <AppLayout />
                </RequireSession>
              }
            >
              <Route index element={<WorkbenchPage />} />
              <Route path="dashboards" element={<DashboardsPage />} />
              <Route path="*" element={<WorkbenchPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </SessionProvider>
    </ThemeProvider>
  );
}
