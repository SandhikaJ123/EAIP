import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";
import fs from "fs";
import https from "https";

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
  
  const sslKeyFile = env.EAIP_SSL_KEYFILE;
  const sslCertFile = env.EAIP_SSL_CERTFILE;
  const httpsConfig =
    sslKeyFile && sslCertFile && fs.existsSync(sslKeyFile) && fs.existsSync(sslCertFile)
      ? { key: fs.readFileSync(sslKeyFile), cert: fs.readFileSync(sslCertFile) }
      : undefined;

  // Legacy Vibe-Trading API
  const legacyApiTarget = env.VITE_API_URL || "http://localhost:8899";
  const legacyApiProxy = { target: legacyApiTarget, changeOrigin: true };
  
  // EAIP API
  // const eaipApiTarget = env.VITE_EAIP_API_URL || "http://localhost:7000";
  // const eaipApiProxy = { target: eaipApiTarget, changeOrigin: true };

  // const eaipApiTarget = env.VITE_EAIP_API_URL || (httpsConfig ? "https://localhost:8000" : "http://localhost:8000");
  const eaipApiTarget = env.VITE_EAIP_API_URL || "https://localhost:8000";
  const eaipApiProxy = { target: eaipApiTarget, changeOrigin: true, secure: false , agent: new https.Agent({ rejectUnauthorized: false })};
  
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
      host: true,
      port: 4554,
      https: httpsConfig,
      allowedHosts: ["eaip.tpfsoftware.com"],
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
