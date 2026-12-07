import { defineConfig } from "vitest/config";

export default defineConfig({
  server: {
    host: "127.0.0.1",
    strictPort: true,
    proxy: {
      "/api": {
        target: process.env.IDEAXIS_UI_GATEWAY ?? "http://127.0.0.1:18640",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api(?=\/)/, ""),
      },
    },
  },
  test: { environment: "jsdom" },
});
