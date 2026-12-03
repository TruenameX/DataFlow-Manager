import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "scaling.spec.ts",
  workers: 1,
  retries: 0,
  timeout: 360000,
  use: {
    baseURL: process.env.DFM_E2E_URL,
    headless: true,
    actionTimeout: 10000,
    screenshot: "off",
    trace: "off",
    video: "off",
  },
  reporter: [["json", { outputFile: process.env.DFM_E2E_REPORT }]],
  outputDir: process.env.DFM_E2E_ARTIFACTS,
});
