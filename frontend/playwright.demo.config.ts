import { defineConfig } from "@playwright/test";

/** Comprueba la copia estática de GitHub Pages. Con DEMO_URL se prueba la publicada en vez de la local. */
const url = process.env.DEMO_URL ?? "http://127.0.0.1:8798/";
export default defineConfig({
  testDir: "e2e-demo",
  workers: 2,
  fullyParallel: true,
  outputDir: "../.cache/e2e-demo",
  use: { baseURL: url, channel: "msedge", viewport: { width: 1440, height: 900 }, locale: "es-ES" },
  webServer: process.env.DEMO_URL ? undefined : { command: "npx vite preview --mode demo --port 8798 --strictPort --host 127.0.0.1", url, reuseExistingServer: false },
});
