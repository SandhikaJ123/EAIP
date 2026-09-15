import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

// Legacy Vibe-Trading proxy paths
const LEGACY_PROXY_PATHS = [
  "/sessions",
  "/swarm/presets",
  "/swarm/runs",
  "/settings/llm",
  "/settings/data-sources",
  "/upload",
  "/shadow-reports",
];

// EAIP API proxy paths
const EAIP_PROXY_PATHS = [
  "/api/v1/auth",
  "/api/v1/conversations",
  "/api/v1/query",
  "/api/v1/documents",
  "/api/v1/admin",
  "/api/v1/sharepoint",
  "/api/v1/settings",
  "/api/v1/chat",
  "/api/v1/db-sources",
  "/health",
];

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  
  // Legacy Vibe-Trading API
  const legacyApiTarget = env.VITE_API_URL || "http://localhost:8899";
  const legacyApiProxy = { target: legacyApiTarget, changeOrigin: true };
  
  // EAIP API
  const eaipApiTarget = env.VITE_EAIP_API_URL || "http://localhost:8000";
  const eaipApiProxy = { target: eaipApiTarget, changeOrigin: true };
  
  const apiProxyWithHtmlFallback = {
    ...legacyApiProxy,
    bypass(req: { headers: { accept?: string } }) {
      if (req.headers.accept?.includes("text/html")) {
        return "/index.html";
      }
    },
  };

  return {
    plugins: [react()],
    resolve: {
      alias: { "@": path.resolve(__dirname, "./src") },
    },
    server: {
      port: 5899,
      proxy: {
        // EAIP API routes
        ...Object.fromEntries(EAIP_PROXY_PATHS.map((p) => [p, eaipApiProxy])),
        
        // Legacy Vibe-Trading routes
        ...Object.fromEntries(LEGACY_PROXY_PATHS.map((p) => [p, legacyApiProxy])),
        
        // SPA RunDetail page — only the two-segment ``/runs/{id}``
        // form should fall back to ``index.html`` on browser navigation.
        // ``/runs/{id}/code`` and ``/runs/{id}/pine`` are API-only and
        // must keep proxying to the backend even when Accept is text/html.
        "^/runs/[^/]+/?$": apiProxyWithHtmlFallback,
        "/runs": legacyApiProxy,
        "/correlation": apiProxyWithHtmlFallback,
        "^/alpha(?:/|$)": legacyApiProxy,
      },
    },
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            "vendor-react": ["react", "react-dom", "react-router-dom"],
            "vendor-charts": ["echarts"],
          },
        },
      },
    },
  };
});
