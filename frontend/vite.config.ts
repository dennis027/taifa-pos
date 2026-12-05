import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig(({ mode }) => {
  // VITE_BASE is the sub-path the app is served from: "/" on the branch hub, "/taifa-pos/" on GitHub Pages.
  const base = loadEnv(mode, ".", "VITE_").VITE_BASE || "/";
  return {
    base,
    plugins: [
      react(),
      VitePWA({
        registerType: "prompt",
        includeAssets: ["icon.svg"],
        manifest: {
          name: "Taifa POS",
          short_name: "Taifa",
          description: "Taifa Bar & Restaurant — offline-first POS",
          theme_color: "#2f5bea",
          background_color: "#f4f6fb",
          display: "standalone",
          orientation: "any",
          icons: [{ src: "icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any maskable" }],
        },
        workbox: {
          globPatterns: ["**/*.{js,css,html,svg,woff2}"],
          navigateFallback: `${base}index.html`,
          navigateFallbackDenylist: [/^\/api\//, /^\/admin\//, /^\/static\//],
          // API calls are never cached by the service worker: offline data lives in IndexedDB.
          runtimeCaching: [],
        },
      }),
    ],
    server: {
      port: 5173,
      proxy: { "/api": "http://localhost:8000", "/admin": "http://localhost:8000", "/static": "http://localhost:8000" },
    },
  };
});
