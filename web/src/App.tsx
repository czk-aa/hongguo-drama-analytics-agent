import { BrowserRouter, Route, Routes } from "react-router-dom";

import { AppLayout } from "@/components/app-layout";
import { ThemeProvider } from "@/components/theme-provider";
import { DashboardsPage } from "@/pages/dashboards";
import { WorkbenchPage } from "@/pages/workbench";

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
