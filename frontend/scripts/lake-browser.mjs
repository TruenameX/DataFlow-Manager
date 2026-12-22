import { chromium, expect } from "@playwright/test";
import assert from "node:assert/strict";
const [origin, source, old, utc] = process.argv.slice(2);
assert(
  /^http:\/\/127\.0\.0\.1:\d+$/.test(origin) && new URL(origin).port !== "5432",
);
const browser = await chromium.launch();
const results = [];
try {
  for (const theme of ["light", "dark"])
    for (const scale of [100, 125, 150]) {
      const context = await browser.newContext({
        viewport: { width: 1440, height: 960 },
        deviceScaleFactor: 2,
        serviceWorkers: "block",
      });
      context.setDefaultTimeout(15000);
      await context.route("**/*", (route) =>
        new URL(route.request().url()).origin === origin
          ? route.continue()
          : route.abort(),
      );
      await context.addInitScript(
        (state) =>
          localStorage.setItem(
            "dfm-ui-v2",
            JSON.stringify({ state, version: 0 }),
          ),
        { theme, scale, explorer: false },
      );
      const page = await context.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.name));
      await page.goto(origin + "/connectors");
      await page.getByLabel("Активное подключение").selectOption(source);
      await page
        .getByRole("button", { name: "Lakehouse", exact: true })
        .click();
      const panel = page.getByRole("region", { name: "Lakehouse Explorer" });
      await panel
        .getByRole("button", { name: "demo.sales", exact: true })
        .press("Enter");
      await panel.getByLabel("Момент UTC").fill(utc);
      await panel.getByRole("button", { name: "Перейти по UTC" }).click();
      await expect(
        panel.getByRole("heading", { name: "demo.sales · снимок " + old }),
      ).toBeVisible();
      await panel.getByRole("button", { name: "Preview", exact: true }).click();
      await expect(
        panel.getByRole("cell", { name: "one", exact: true }),
      ).toBeVisible();
      await expect(
        panel.getByRole("cell", { name: "two", exact: true }),
      ).toBeVisible();
      const box = await panel.evaluate((e) => ({
        width: e.clientWidth,
        scroll: e.scrollWidth,
        font: getComputedStyle(document.documentElement).fontSize,
        theme: document.documentElement.dataset.theme,
      }));
      assert.equal(box.theme, theme);
      assert.equal(box.font, scale * 0.16 + "px");
      const overlaps = await panel.evaluate((e) => {
        const boxes = [...e.querySelectorAll("input,button,select,summary")]
          .map((el) => el.getBoundingClientRect())
          .filter((b) => b.height && b.width);
        return boxes.filter((a, i) =>
          boxes
            .slice(i + 1)
            .some(
              (b) =>
                Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
                Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1,
            ),
        ).length;
      });
      assert.equal(overlaps, 0);
      assert(box.scroll <= box.width + 1 && !errors.length);
      results.push({
        theme,
        scale,
        ...box,
        overlaps,
        keyboard: "PASS",
        preview: "PASS",
      });
      await context.close();
    }
  console.log(JSON.stringify(results));
} finally {
  await browser.close();
}
