import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "execution.spec.ts",
  workers: 1,
  retries: 0,
  timeout: 300000,
  use: {
    baseURL: process.env.DFM_E2E_URL,
    headless: true,
    actionTimeout: 15000,
    screenshot: "off",
    trace: "off",
    video: "off",
    launchOptions: { args: ["--disable-crash-reporter"] },
  },
  reporter: [
    [
      "json",
      {
        outputFile:
          process.env.DFM_EXECUTION_REPORT ??
          "test-results/execution.private.json",
      },
    ],
  ],
  outputDir: process.env.DFM_EXECUTION_ARTIFACTS ?? "test-results",
});
