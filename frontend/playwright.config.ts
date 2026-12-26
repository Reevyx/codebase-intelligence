import { defineConfig } from "@playwright/test";

const port = 8799;
export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/setup.ts",
  workers: 1,
  timeout: 45_000,
  outputDir: "../.cache/e2e/results",
  use: { baseURL: `http://127.0.0.1:${port}`, channel: "msedge", viewport: { width: 1440, height: 900 }, locale: "es-ES" },
  webServer: {
    command: `"../backend/.venv/Scripts/python.exe" -m codeintel --port ${port}`,
    cwd: "../backend",
    env: { CODEINTEL_DATA_DIR: "D:/CodebaseIntelligence/.cache/e2e/data", CODEINTEL_AI_PROVIDER: "" },
    url: `http://127.0.0.1:${port}/api/health`,
    timeout: 60_000,
    reuseExistingServer: false,
  },
});
