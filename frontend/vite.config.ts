import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/** `--mode demo` compila la copia estática para GitHub Pages, con las respuestas de `demo/` (ver scripts/grabar_demo.py). */
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8765" } },
  ...(mode === "demo" ? { base: "./" } : {}),
  build: { chunkSizeWarningLimit: 1500, ...(mode === "demo" ? { outDir: "dist-demo" } : {}) },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"], setupFiles: ["src/test-setup.ts"] },
}));
