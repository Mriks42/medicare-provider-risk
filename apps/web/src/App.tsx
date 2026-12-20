import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router";
import { AppShell } from "@/components/AppShell";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api";
import { AuthProvider, useAuth } from "@/lib/auth";
import { LoginPage } from "@/pages/LoginPage";
import { RiskListPage } from "@/pages/RiskListPage";

// Chart pages load on demand: Recharts is most of the bundle, and the list doesn't need it.
const ProviderPage = lazy(() => import("@/pages/ProviderPage").then((m) => ({ default: m.ProviderPage })));
const PeersPage = lazy(() => import("@/pages/PeersPage").then((m) => ({ default: m.PeersPage })));
const ModelPage = lazy(() => import("@/pages/ModelPage").then((m) => ({ default: m.ModelPage })));
const HealthPage = lazy(() => import("@/pages/HealthPage").then((m) => ({ default: m.HealthPage })));
const AskPage = lazy(() => import("@/pages/AskPage").then((m) => ({ default: m.AskPage })));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      refetchOnWindowFocus: false,
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
    },
  },
});

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return null;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return children;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <TooltipProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
              <Route
                element={
                  <RequireAuth>
                    <Suspense fallback={null}>
                      <AppShell />
                    </Suspense>
                  </RequireAuth>
                }
              >
                <Route index element={<RiskListPage />} />
                <Route path="providers/:npi" element={<ProviderPage />} />
                <Route path="peers" element={<PeersPage />} />
                <Route path="model" element={<ModelPage />} />
                <Route path="health" element={<HealthPage />} />
                <Route path="ask" element={<AskPage />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
