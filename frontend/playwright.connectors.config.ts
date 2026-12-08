import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "connectors.spec.ts",
  workers: 1,
  retries: 0,
  timeout: 240000,
  use: {
    baseURL: process.env.DFM_E2E_URL,
    headless: true,
    actionTimeout: 20000,
    screenshot: "off",
    trace: "off",
    video: "off",
  },
  reporter: [["json", { outputFile: process.env.DFM_CONNECTOR_REPORT }]],
  outputDir: process.env.DFM_CONNECTOR_ARTIFACTS,
});
