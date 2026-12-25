import { chromium } from "@playwright/test";
import assert from "node:assert/strict";
const browser = await chromium.launch();
const passed = [];
try {
  for (const theme of ["light", "dark"])
    for (const scale of [100, 125, 150]) {
      const page = await browser.newPage({
        viewport: { width: 1440, height: 900 },
      });
      await page.addInitScript(
        ({ theme, scale }) =>
          localStorage.setItem(
            "dfm-ui-v2",
            JSON.stringify({ state: { theme, scale }, version: 0 }),
          ),
        { theme, scale },
      );
      const response = page.waitForResponse((r) =>
        r.url().endsWith("/api/v1/execution/backends"),
      );
      await page.goto(process.argv[2] + "/settings");
      assert.equal((await (await response).json()).default, "local");
      if (process.env.DFM_BROWSER_TLS) {
        const check=page.waitForResponse(r=>r.url().endsWith("/api/v1/execution/backends/check"));
        await page.getByRole("button",{name:"Проверить mTLS"}).click({timeout:5000});
        const proof=await (await check).json();
        assert.equal(proof.identity.cluster,"demo");
        assert.equal(proof.submission,false);
        await page.getByText(/Шлюз подтвердил профиль/).waitFor({timeout:5000});
        await page.goto(process.argv[2]+"/execution");
        await page.getByText(/История исполнений|История запусков|Исполнение|Выполнение/).first().waitFor({timeout:5000});
        await page.goto(process.argv[2]+"/settings");
      } else await page
        .getByText("Нет зарегистрированных шлюзов", { exact: false })
        .first()
        .waitFor({ state: "attached", timeout: 5000 });
      assert.equal(
        await page.getByLabel("Тема", { exact: true }).inputValue(),
        theme,
      );
      assert.equal(
        await page
          .locator("select")
          .filter({ has: page.locator('option[value="125"]') })
          .first()
          .inputValue(),
        String(scale),
      );
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      passed.push({theme,scale,mtls:!!process.env.DFM_BROWSER_TLS});
      await page.close();
    }
  console.log(JSON.stringify(passed));
} finally {
  await browser.close();
}
