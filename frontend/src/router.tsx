import { Suspense, lazy, type ComponentType, useEffect } from "react";
import { createBrowserRouter, Navigate, useNavigate } from "react-router-dom";
import { useAuthStore } from "@/stores/authStore";

// EAIP Pages
const Login = lazy(() => import("@/pages/Login").then((m) => ({ default: m.Login })));
const Chat = lazy(() => import("@/pages/Chat").then((m) => ({ default: m.Chat })));
const Documents = lazy(() => import("@/pages/Documents").then((m) => ({ default: m.Documents })));
const Admin = lazy(() => import("@/pages/Admin").then((m) => ({ default: m.Admin })));
const Demi = lazy(() => import("@/pages/Demi").then((m) => ({ default: m.Demi })));

// Legacy pages (kept for backward compatibility — not used in EAIP)
const Home = lazy(() => import("@/pages/Home").then((m) => ({ default: m.Home })));
const Agent = lazy(() => import("@/pages/Agent").then((m) => ({ default: m.Agent })));
const RunDetail = lazy(() =>
  import("@/pages/RunDetail").then((m) => ({ default: m.RunDetail })),
);
const Compare = lazy(() =>
  import("@/pages/Compare").then((m) => ({ default: m.Compare })),
);
const Settings = lazy(() =>
  import("@/pages/Settings").then((m) => ({ default: m.Settings })),
);
const Correlation = lazy(() =>
  import("@/pages/Correlation").then((m) => ({ default: m.Correlation })),
);
const AlphaZoo = lazy(() =>
  import("@/pages/AlphaZoo").then((m) => ({ default: m.AlphaZoo })),
);

function PageLoader() {
  return (
    <div className="flex h-screen items-center justify-center bg-background text-muted-foreground">
      <div className="flex flex-col items-center gap-4">
        <div className="w-10 h-10 border-4 border-blue-500/30 border-t-blue-500 rounded-full animate-spin" />
        <span>Loading…</span>
      </div>
    </div>
  );
}

function wrap(Component: ComponentType) {
  return (
    <Suspense fallback={<PageLoader />}>
      <Component />
    </Suspense>
  );
}

// Protected route wrapper
function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { isAuthenticated, isLoading, checkAuth } = useAuthStore();
  const navigate = useNavigate();

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      navigate('/login');
    }
  }, [isAuthenticated, isLoading, navigate]);

  if (isLoading) {
    return <PageLoader />;
  }

  if (!isAuthenticated) {
    return null;
  }

  return <>{children}</>;
}

// Public route wrapper (redirects to chat if authenticated)
function PublicRoute({ children }: { children: React.ReactNode }) {
  const { isAuthenticated, isLoading, checkAuth } = useAuthStore();
  const navigate = useNavigate();

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    if (!isLoading && isAuthenticated) {
      navigate('/chat');
    }
  }, [isAuthenticated, isLoading, navigate]);

  if (isLoading) {
    return <PageLoader />;
  }

  return <>{children}</>;
}

export const router = createBrowserRouter([
  // EAIP Routes (Primary)
  { 
    path: "/", 
    element: <Navigate to="/chat" replace /> 
  },
  { 
    path: "/login", 
    element: (
      <PublicRoute>
        {wrap(Login)}
      </PublicRoute>
    )
  },
  { 
    path: "/chat", 
    element: (
      <ProtectedRoute>
        {wrap(Chat)}
      </ProtectedRoute>
    )
  },
  { 
    path: "/documents", 
    element: (
      <ProtectedRoute>
        {wrap(Documents)}
      </ProtectedRoute>
    )
  },
  {
    path: "/demi",
    element: (
      <ProtectedRoute>
        {wrap(Demi)}
      </ProtectedRoute>
    )
  },
  { 
    path: "/admin", 
    element: (
      <ProtectedRoute>
        {wrap(Admin)}
      </ProtectedRoute>
    )
  },
  
  // Legacy Routes (not used in EAIP — retained for reference)
  { path: "/legacy", element: wrap(Home) },
  { path: "/legacy/agent", element: wrap(Agent) },
  { path: "/legacy/settings", element: wrap(Settings) },
  { path: "/legacy/runs/:runId", element: wrap(RunDetail) },
  { path: "/legacy/compare", element: wrap(Compare) },
  { path: "/legacy/correlation", element: wrap(Correlation) },
  { path: "/legacy/alpha-zoo", element: wrap(AlphaZoo) },
  { path: "/legacy/alpha-zoo/bench", element: wrap(AlphaZoo) },
  { path: "/legacy/alpha-zoo/:alphaId", element: wrap(AlphaZoo) },
]);
