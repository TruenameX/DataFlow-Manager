import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: ["metadata.spec.ts", "console.spec.ts"],
  workers: 1,
  retries: 0,
  timeout: 480000,
  use: {
    baseURL: process.env.DFM_E2E_URL,
    headless: true,
    actionTimeout: 10000,
    screenshot: "off",
    trace: "off",
    video: "off",
    launchOptions: { args: ["--disable-crash-reporter"] },
  },
  reporter: [["json", { outputFile: process.env.DFM_METADATA_REPORT }]],
  outputDir: process.env.DFM_METADATA_ARTIFACTS,
});
