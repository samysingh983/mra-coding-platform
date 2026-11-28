import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import LoginPage from "./auth/LoginPage";
import Layout from "./components/Layout";
import AccessLogPage from "./features/admin/AccessLogPage";
import UsersPage from "./features/admin/UsersPage";
import QueuePage from "./features/queue/QueuePage";
import UploadsPage from "./features/uploads/UploadsPage";
import type { Role } from "./types";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 15_000 } },
});

function RequireAuth({ children, role }: { children: ReactNode; role?: Role }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="center muted">Loading…</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  if (role && user.role !== role) return <Navigate to="/queue" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              element={
                <RequireAuth>
                  <Layout />
                </RequireAuth>
              }
            >
              <Route path="/" element={<Navigate to="/queue" replace />} />
              {/* C2 work queue; /queue/:memberId opens the member drill-down in the right pane */}
              <Route path="/queue" element={<QueuePage />} />
              <Route path="/queue/:memberId" element={<QueuePage />} />
              {/* C1 ingestion (admin only) */}
              <Route path="/uploads" element={<RequireAuth role="admin"><UploadsPage /></RequireAuth>} />
              {/* C4 admin */}
              <Route path="/admin/users" element={<RequireAuth role="admin"><UsersPage /></RequireAuth>} />
              <Route path="/admin/access-log" element={<RequireAuth role="admin"><AccessLogPage /></RequireAuth>} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
