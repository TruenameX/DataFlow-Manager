import { chromium, expect } from "@playwright/test";
import { writeFileSync } from "node:fs";
import { resolve } from "node:path";
const browser = await chromium.launch({
  headless: true,
  args: ["--disable-crash-reporter"],
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
    colorScheme: "dark",
  });
  let sourceRequests = 0;
  page.on("request", (r) => {
    if (r.method() === "POST" && /\/(check|collections|schemas)$/.test(r.url()))
      sourceRequests++;
  });
  await page.goto(process.env.DFM_E2E_URL + "/metadata");
  await page
    .getByLabel("Источник метаданных")
    .selectOption(process.env.DFM_METADATA_SOURCE);
  const row = page
    .locator(".metadata-page tbody tr")
    .filter({ hasText: "child" });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "Открыть", exact: true }).click();
  await page.getByRole("tab", { name: "Columns", exact: true }).click();
  await expect(
    page.locator(".metadata-inspector").getByText("changed", { exact: true }),
  ).toBeVisible();
  await page
    .locator(".metadata-inspector")
    .getByText("changed", { exact: true })
    .scrollIntoViewIfNeeded();
  expect(sourceRequests).toBe(0);
  await page.screenshot({
    path: resolve("../tests/v03/screenshots/offline-saved.png"),
  });
  writeFileSync(
    resolve("../tests/v03/offline-browser-summary.json"),
    JSON.stringify(
      {
        status: "PASS",
        sourceOfflineVerifiedByHarness: true,
        realBackend: true,
        sourceRequests,
        persistedColumnVisible: true,
      },
      null,
      2,
    ),
  );
} finally {
  await browser.close();
}
