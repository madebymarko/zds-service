import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

/**
 * The API sets an httpOnly session cookie; proxying keeps the browser on one
 * origin so the cookie is simply sent, with no CORS dance in dev.
 */
const apiProxy = {
  "/api": {
    target: "http://localhost:8000",
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/api/, ""),
  },
};

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      // injectManifest so src/sw.ts is our own service worker: it handles push
      // as well as shell caching, and a generated worker cannot do the former.
      strategies: "injectManifest",
      srcDir: "src",
      filename: "sw.ts",
      registerType: "prompt",
      injectManifest: { globPatterns: ["**/*.{js,css,html,svg,png,webmanifest}"] },
      devOptions: { enabled: true, type: "module" },
      manifest: {
        // A stable identity, so a later start_url change is not a new app.
        id: "/",
        name: "ZDS Service",
        short_name: "ZDS",
        description:
          "Report a fault on your CCTV, gate, intercom or alarm installation.",
        theme_color: "#0f172a",
        background_color: "#0f172a",
        display: "standalone",
        orientation: "portrait",
        start_url: "/",
        scope: "/",
        icons: [
          { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
          {
            // Full bleed, mark inside the safe zone: Android crops it to its
            // own icon shape. The rounded icon above would lose its corners.
            src: "/icon-maskable-512.png",
            sizes: "512x512",
            type: "image/png",
            purpose: "maskable",
          },
        ],
      },
    }),
  ],
  // Phones need https for push (and iOS for install). In development that comes
  // from a tunnel such as `cloudflared tunnel --url http://localhost:4173`, whose
  // random *.trycloudflare.com host Vite must be told to accept.
  server: { port: 5173, proxy: apiProxy, allowedHosts: [".trycloudflare.com"] },
  // `vite preview` serves the real build — the one with the real service
  // worker — so it needs the same proxy to reach the API. Test phones on this.
  preview: { port: 4173, proxy: apiProxy, allowedHosts: [".trycloudflare.com"] },
  build: { sourcemap: true },
});
