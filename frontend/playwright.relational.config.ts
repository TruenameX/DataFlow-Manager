import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/e2e", testMatch: "relational.spec.ts", workers: 1, retries: 0, timeout: 240000,
  use: { baseURL: process.env.DFM_E2E_URL, headless: true, actionTimeout: 25000, screenshot: "off", trace: "off", video: "off" },
  reporter: [["json", { outputFile: process.env.DFM_RELATIONAL_REPORT }]], outputDir: process.env.DFM_RELATIONAL_ARTIFACTS,
});
