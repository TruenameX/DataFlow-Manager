import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e",
  testIgnore: [
    "**/scaling.spec.ts",
    "**/metadata.spec.ts",
    "**/execution.spec.ts",
  ],
  workers: 1,
  retries: 0,
  timeout: 180000,
  use: {
    baseURL: process.env.DFM_E2E_URL,
    headless: true,
    actionTimeout: 10000,
    screenshot: "off",
    launchOptions: { args: ["--disable-crash-reporter"] },
    trace: "off",
    video: "off",
  },
  reporter: [
    [
      "json",
      {
        outputFile:
          process.env.DFM_E2E_REPORT ??
          "../tests/v02/browser-results.private.json",
      },
    ],
  ],
  outputDir: process.env.DFM_E2E_ARTIFACTS ?? "test-results",
});
