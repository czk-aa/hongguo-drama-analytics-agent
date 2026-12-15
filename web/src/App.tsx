import { lazy } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import { AppLayout } from "@/components/app-layout";
import { ThemeProvider } from "@/components/theme-provider";

const WorkbenchPage = lazy(() =>
  import("@/pages/workbench").then((module) => ({ default: module.WorkbenchPage })),
);
const DashboardsPage = lazy(() =>
  import("@/pages/dashboards").then((module) => ({ default: module.DashboardsPage })),
);

export default function App() {
  return (
    <ThemeProvider>
      <BrowserRouter basename="/app">
        <Routes>
          <Route element={<AppLayout />}>
            <Route index element={<WorkbenchPage />} />
            <Route path="dashboards" element={<DashboardsPage />} />
            <Route path="*" element={<WorkbenchPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </ThemeProvider>
  );
}
