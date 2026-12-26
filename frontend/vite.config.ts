import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/** `--mode web` compila la página de GitHub Pages: sin servidor, con el motor de `engine/` (ver web/montar.py). */
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  worker: { format: "es" },
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8765" } },
  ...(mode === "web" ? { base: "./" } : {}),
  build: { chunkSizeWarningLimit: 1500, ...(mode === "web" ? { outDir: "dist-web" } : {}) },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"], setupFiles: ["src/test-setup.ts"] },
}));
