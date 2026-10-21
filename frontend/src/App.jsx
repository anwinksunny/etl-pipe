import { BrowserRouter, Navigate, Outlet, Route, Routes } from "react-router-dom";
import Navbar from "./components/layout/Navbar";
import Sidebar from "./components/layout/Sidebar";
import Footer from "./components/layout/Footer";
import { PipelineProvider, usePipeline } from "./context/PipelineContext";
import routes from "./routes";

function AppLayout() {
  const { summary, wsStatus } = usePipeline();

  return (
    <div className="flex min-h-screen flex-col">
      <Navbar wsStatus={wsStatus} storage={summary.storage} />
      <div className="flex flex-1">
        <Sidebar
          pendingQuarantine={summary.quarantine?.pending || 0}
          openAlerts={summary.fraud?.open || 0}
        />
        <main className="min-w-0 flex-1 p-4 lg:p-6">
          <Outlet />
        </main>
      </div>
      <Footer />
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <PipelineProvider>
        <Routes>
          <Route element={<AppLayout />}>
            {routes.map((route) => (
              <Route key={route.path} path={route.path} element={route.element} />
            ))}
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </PipelineProvider>
    </BrowserRouter>
  );
}
