import { test, expect, type Page } from "@playwright/test";
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
const out = path.resolve("../tests/ui_scaling");
const viewports = [
  { width: 1024, height: 768 },
  { width: 1280, height: 800 },
  { width: 1440, height: 900 },
  { width: 1536, height: 960 },
  { width: 1792, height: 1120 },
  { width: 1920, height: 1080 },
];
const shots: string[] = [];
const metrics: unknown[] = [];
async function loaded(page: Page, screen: string) {
  await expect(page.locator("h1")).toBeVisible();
  if (screen === "catalog")
    await expect(page.locator("tbody tr").first()).toBeVisible();
}
async function assertNoPageOverflow(page: Page) {
  expect(
    await page.evaluate(
      () =>
        document.documentElement.scrollWidth <= innerWidth + 1 &&
        document.documentElement.scrollHeight <= innerHeight + 1,
    ),
  ).toBe(true);
}
async function capture(page: Page, name: string) {
  await page.mouse.move(0, 0);
  await page.screenshot({ path: path.join(out, "screenshots", name + ".png") });
  shots.push(name);
}
async function setAppearance(page: Page, scale: number, theme: string) {
  await page.goto("/settings");
  await page
    .getByLabel("Масштаб интерфейса", { exact: true })
    .selectOption(String(scale));
  await page.getByLabel("Тема", { exact: true }).selectOption(theme);
  await page.getByLabel("Плотность", { exact: true }).selectOption("standard");
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
  const effective = (await page.viewportSize())!.width / (scale / 100);
  await page
    .getByLabel("Показывать Explorer", { exact: true })
    .setChecked(effective > 1050);
  await page.getByLabel("Показывать результаты", { exact: true }).uncheck();
}

test("readable scale/density, real CRUD/check, complete visual matrix and HiDPI", async ({
  page,
  request,
  browser,
}) => {
  test.skip(
    !process.env.DFM_E2E_URL,
    "Requires attested isolated live harness",
  );
  mkdirSync(path.join(out, "screenshots"), { recursive: true });
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  let checks = 0;
  // Start with a genuine legacy v0.2 preference record (no scale field).
  await page.addInitScript(() => {
    if (!localStorage.getItem("dfm-ui-v2"))
      localStorage.setItem(
        "dfm-ui-v2",
        JSON.stringify({
          state: {
            theme: "dark",
            density: "compact",
            explorerWidth: 300,
            outputHeight: 220,
          },
          version: 0,
        }),
      );
  });
  await page.setViewportSize({ width: 1536, height: 960 });
  await page.goto("/settings");
  await expect(
    page.getByLabel("Масштаб интерфейса", { exact: true }),
  ).toHaveValue("100");
  await expect(page.getByLabel("Плотность", { exact: true })).toHaveValue(
    "compact",
  );
  await page
    .getByRole("button", { name: "Установить 125%", exact: true })
    .click();
  await page
    .getByLabel("Плотность", { exact: true })
    .selectOption("comfortable");
  await page.reload();
  await expect(
    page.getByLabel("Масштаб интерфейса", { exact: true }),
  ).toHaveValue("125");
  await expect(page.getByLabel("Плотность", { exact: true })).toHaveValue(
    "comfortable",
  );
  await page.getByLabel("Плотность", { exact: true }).selectOption("standard");
  const base = await page
    .locator("h1")
    .evaluate((e) => parseFloat(getComputedStyle(e).fontSize));
  expect(base).toBe(35);
  await page.getByLabel("Плотность", { exact: true }).selectOption("compact");
  expect(
    await page
      .locator("h1")
      .evaluate((e) => parseFloat(getComputedStyle(e).fontSize)),
  ).toBe(base);
  await page.getByLabel("Плотность", { exact: true }).selectOption("standard");
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/check")) checks++;
  });
  for (const scale of [90, 100, 110, 125, 150]) {
    await page
      .getByLabel("Масштаб интерфейса", { exact: true })
      .selectOption(String(scale));
    expect(
      await page
        .locator("h1")
        .evaluate((e) => parseFloat(getComputedStyle(e).fontSize)),
    ).toBeCloseTo((28 * scale) / 100, 1);
  }
  await page
    .getByLabel("Масштаб интерфейса", { exact: true })
    .selectOption("125");
  const restarted = await browser.newContext({
    baseURL: process.env.DFM_E2E_URL,
    storageState: await page.context().storageState(),
  });
  try {
    const fresh = await restarted.newPage();
    await fresh.goto("/settings");
    await expect(
      fresh.getByLabel("Масштаб интерфейса", { exact: true }),
    ).toHaveValue("125");
    await expect(fresh.getByLabel("Плотность", { exact: true })).toHaveValue(
      "standard",
    );
  } finally {
    await restarted.close();
  }
  const name = "UI Readability " + Date.now();
  let id = "";
  try {
    await page
      .getByRole("button", { name: "Источники данных", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Новый источник", exact: true })
      .click();
    for (const [label, value] of [
      ["Название", name],
      ["Host", "127.0.0.1"],
      ["Port", process.env.DFM_E2E_TARGET_PORT!],
      ["Database", "postgres"],
      ["Username", "spike003"],
      ["Пароль", process.env.DFM_E2E_TARGET_PASSWORD!],
    ])
      await page.getByLabel(label, { exact: true }).fill(value);
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
    id = page.url().split("/").pop()!;
    if (process.env.DFM_E2E_LEDGER)
      appendFileSync(
        process.env.DFM_E2E_LEDGER,
        JSON.stringify({ id, name }) + "\n",
        { mode: 0o600 },
      );
    expect(checks).toBe(0);
    await page
      .getByRole("button", { name: "Проверить подключение", exact: true })
      .click();
    await expect(
      page
        .locator(".check-summary")
        .getByText("Подключение установлено", { exact: true }),
    ).toBeVisible();
    expect(checks).toBe(1);
    await page
      .getByRole("button", { name: `Редактировать ${name}`, exact: true })
      .click();
    await page.getByLabel("Название", { exact: true }).fill(name + " edited");
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: `Удалить ${name} edited`, exact: true })
      .click();
    await page.getByRole("button", { name: "Отмена", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    // Pointer resize at125%: preferences remain logical, actual panel movement follows CSS pixels.
    await page.goto("/settings");
    await page.getByLabel("Показывать Explorer", { exact: true }).check();
    const handle = page.getByRole("separator", { name: "Ширина Explorer" });
    const before = Number(await handle.getAttribute("aria-valuenow"));
    const box = await handle.boundingBox();
    expect(box).not.toBeNull();
    await page.mouse.move(box!.x + 2, box!.y + 80);
    await page.mouse.down();
    await page.mouse.move(box!.x + 27, box!.y + 80);
    await page.mouse.up();
    await expect(handle).toHaveAttribute("aria-valuenow", String(before + 20));
    await page.getByLabel("Показывать результаты", { exact: true }).check();
    const outputHandle = page.getByRole("separator", {
      name: "Высота Output Panel",
    });
    await outputHandle.focus();
    await page.keyboard.press("ArrowUp");
    const outputBefore = Number(
      await outputHandle.getAttribute("aria-valuenow"),
    );
    const outputBox = await outputHandle.boundingBox();
    await page.mouse.move(outputBox!.x + 100, outputBox!.y + 2);
    await page.mouse.down();
    await page.mouse.move(outputBox!.x + 100, outputBox!.y - 23);
    await page.mouse.up();
    await expect(outputHandle).toHaveAttribute(
      "aria-valuenow",
      String(outputBefore + 20),
    );
    await capture(page, "extra-1536-125-output");
    await page
      .getByRole("button", { name: "Свернуть результаты", exact: true })
      .click();
    const settingsButton = page
      .getByRole("button", { name: "Настройки", exact: true })
      .first();
    await settingsButton.focus();
    await expect(page.getByRole("tooltip")).toContainText("Настройки");
    expect(
      await page
        .getByRole("tooltip")
        .evaluate((e) => getComputedStyle(e).fontSize),
    ).toBe("17.5px");
    await page.keyboard.press("Control+k");
    await expect(page.getByLabel("Быстрый поиск источников")).toBeFocused();
    await page.keyboard.press("Escape");
    await page.goto("/settings");
    await page.getByLabel("Показывать Explorer", { exact: true }).check();
    const contextToggle = page.getByLabel(`Меню ${name} edited`, {
      exact: true,
    });
    await contextToggle.scrollIntoViewIfNeeded();
    await contextToggle.click();
    const contextMenu = contextToggle.locator("..").locator("div");
    await expect(
      contextMenu.getByRole("button", { name: "Удалить", exact: true }),
    ).toBeInViewport();
    const contextBox = await contextMenu.boundingBox();
    expect(contextBox!.y).toBeGreaterThanOrEqual(0);
    expect(contextBox!.y + contextBox!.height).toBeLessThanOrEqual(960);
    await capture(page, "extra-1536-125-context-menu");
    await contextToggle.click();
    // Every requested CSS viewport, theme, scale and principal screen. No filled passwords.
    for (const viewport of process.env.DFM_UI_SCALING_QUICK ? [] : viewports)
      for (const theme of ["light", "dark"])
        for (const scale of [100, 125, 150]) {
          await page.setViewportSize(viewport);
          await setAppearance(page, scale, theme);
          for (const [screen, url] of [
            ["dashboard", "/"],
            ["catalog", "/sources"],
            ["detail", `/sources/${id}`],
            ["create", "/sources/new"],
            ["edit", `/sources/${id}`],
            ["check", `/sources/${id}`],
            ["delete", `/sources/${id}`],
            ["settings", "/settings"],
          ]) {
            await page.goto(url);
            await loaded(page, screen);
            if (screen === "edit")
              await page
                .getByRole("button", {
                  name: `Редактировать ${name} edited`,
                  exact: true,
                })
                .click();
            if (screen === "check")
              await page
                .getByRole("tab", { name: "Connection Check", exact: true })
                .click();
            if (screen === "delete") {
              await page
                .getByRole("button", {
                  name: `Удалить ${name} edited`,
                  exact: true,
                })
                .click();
              const dialog = page.getByRole("dialog", {
                name: "Удалить конфигурацию?",
              });
              const bounds = await dialog.boundingBox();
              expect(bounds!.x).toBeGreaterThanOrEqual(0);
              expect(bounds!.y).toBeGreaterThanOrEqual(0);
              expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(
                viewport.height + 1,
              );
            }
            await assertNoPageOverflow(page);
            if (screen === "create" || screen === "edit") {
              await page
                .getByRole("button", { name: "Сохранить", exact: true })
                .scrollIntoViewIfNeeded();
              await expect(
                page.getByRole("button", { name: "Сохранить", exact: true }),
              ).toBeInViewport();
              await page.locator(".workspace").evaluate((e) => {
                e.scrollTop = 0;
              });
            }
            if (screen === "check") {
              await page
                .getByRole("button", {
                  name: "Проверить подключение",
                  exact: true,
                })
                .scrollIntoViewIfNeeded();
              await expect(
                page.getByRole("button", {
                  name: "Проверить подключение",
                  exact: true,
                }),
              ).toBeInViewport();
              await page.locator(".workspace").evaluate((e) => {
                e.scrollTop = 0;
              });
            }
            await capture(
              page,
              `${theme}-${viewport.width}x${viewport.height}-${scale}-${screen}`,
            );
            if (screen === "catalog")
              metrics.push(
                await page.evaluate(() => ({
                  kind: "table",
                  viewport: [innerWidth, innerHeight],
                  scale:
                    document.documentElement.style.getPropertyValue(
                      "--ui-scale",
                    ),
                  table: getComputedStyle(document.querySelector("table")!)
                    .fontSize,
                  row: document
                    .querySelector("tbody tr")!
                    .getBoundingClientRect().height,
                  tab: document
                    .querySelector(".workspace-tabs")!
                    .getBoundingClientRect().height,
                  status: getComputedStyle(
                    document.querySelector(".status-bar")!,
                  ).fontSize,
                  body: getComputedStyle(document.body).fontSize,
                })),
              );
            if (screen === "settings")
              metrics.push(
                await page.evaluate(() => ({
                  viewport: [innerWidth, innerHeight],
                  dpr: devicePixelRatio,
                  scale:
                    document.documentElement.style.getPropertyValue(
                      "--ui-scale",
                    ),
                  root: getComputedStyle(document.documentElement).fontSize,
                  heading: getComputedStyle(document.querySelector("h1")!)
                    .fontSize,
                  button: document
                    .querySelector(".scale-shortcut")!
                    .getBoundingClientRect().height,
                  icon: document
                    .querySelector(".global-header .icon-button svg")!
                    .getBoundingClientRect().width,
                  header: document
                    .querySelector("header")!
                    .getBoundingClientRect().height,
                  activity: document
                    .querySelector("nav")!
                    .getBoundingClientRect().width,
                })),
              );
            if (screen === "delete")
              await page
                .getByRole("button", { name: "Отмена", exact: true })
                .click();
          }
        }
    // DPR2 is physical raster density; CSS sizes remain the same at125%.
    const retina = await browser.newContext({
      baseURL: process.env.DFM_E2E_URL,
      viewport: { width: 1536, height: 960 },
      deviceScaleFactor: 2,
    });
    try {
      const hi = await retina.newPage();
      await hi.goto("/settings");
      await hi
        .getByRole("button", { name: "Установить 125%", exact: true })
        .click();
      expect(
        await hi.locator("h1").evaluate((e) => getComputedStyle(e).fontSize),
      ).toBe("35px");
      await hi.screenshot({
        path: path.join(
          out,
          "screenshots",
          "retina-dpr2-1536-125-settings.png",
        ),
      });
    } finally {
      await retina.close();
    }
    await page.goto(`/sources/${id}`);
    await page
      .getByRole("button", { name: `Удалить ${name} edited`, exact: true })
      .click();
    await page
      .getByRole("button", { name: "Удалить конфигурацию", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Источники данных", exact: true }),
    ).toBeVisible();
    id = "";
    expect(errors).toEqual([]);
    writeFileSync(
      path.join(
        out,
        process.env.DFM_UI_SCALING_QUICK
          ? "targeted-summary.json"
          : "visual-summary.json",
      ),
      JSON.stringify(
        {
          status: "PASS",
          screenshots: shots,
          metrics,
          realCRUD: true,
          realCheck: true,
          HiDPI: "DPR2 CSS heading35px at125%",
          pageErrors: errors,
        },
        null,
        2,
      ),
    );
  } finally {
    if (id)
      try {
        await request.delete("/api/v1/sources/" + id);
      } catch {}
  }
});
