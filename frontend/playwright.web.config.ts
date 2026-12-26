import { defineConfig } from "@playwright/test";

/** Comprueba la página que se publica. Con WEB_URL se prueba la publicada en vez de la local. */
const url = process.env.WEB_URL ?? "http://127.0.0.1:8798/";
export default defineConfig({
  testDir: "e2e-web",
  workers: 2,
  fullyParallel: true,
  timeout: 90_000,
  outputDir: "../.cache/e2e-web/results",
  use: { baseURL: url, channel: "msedge", viewport: { width: 1440, height: 900 }, locale: "es-ES" },
  webServer: process.env.WEB_URL ? undefined : { command: "npx vite preview --mode web --port 8798 --strictPort --host 127.0.0.1", url, reuseExistingServer: true },
});
