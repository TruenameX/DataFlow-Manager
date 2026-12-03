import { test, expect } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
const source = process.env.DFM_METADATA_SOURCE!;
const source18 = process.env.DFM_METADATA_SOURCE18!;
const schema = process.env.DFM_METADATA_SCHEMA!;
const out = resolve("../tests/v03/screenshots");
test("real metadata collection, saved explorer, inspector, comparison, exports and scaled themes", async ({
  page,
  request,
}) => {
  test.skip(!process.env.DFM_E2E_URL, "Requires attested v03 harness");
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  let collectionRequests = 0;
  page.on("request", (r) => {
    if (
      r.method() === "POST" &&
      /metadata\/(collections|schemas)$/.test(r.url())
    )
      collectionRequests++;
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/metadata");
  await expect(
    page.getByRole("heading", { name: "Метаданные", exact: true }),
  ).toBeVisible();
  await page
    .getByLabel("Источник метаданных", { exact: true })
    .selectOption(source);
  await expect(
    page.getByRole("button", { name: "Загрузить / обновить", exact: true }),
  ).toBeEnabled();
  await expect(page.getByLabel("Снимок метаданных")).not.toHaveValue("");
  expect(collectionRequests).toBe(0);
  await page
    .getByRole("button", { name: "Загрузить / обновить", exact: true })
    .click();
  const scope = page.getByRole("dialog", { name: "Область сбора метаданных" });
  await expect(scope).toBeVisible({ timeout: 20000 });
  await scope.getByLabel(schema, { exact: true }).check();
  await scope.getByRole("button", { name: "Собрать выбранные схемы" }).click();
  await expect(scope).not.toBeVisible();
  await expect(page.locator(".metadata-job")).not.toBeVisible({
    timeout: 30000,
  });
  await expect(page.locator(".metadata-snapshot-info .badge")).toHaveText(
    "Сохранённый снимок",
  );
  expect(collectionRequests).toBe(2);
  const schemaSummary = page
    .locator(".metadata-tree summary")
    .filter({ hasText: new RegExp("^" + schema + "$") });
  await schemaSummary.click();
  await schemaSummary
    .locator("..")
    .getByText("Таблицы", { exact: true })
    .click();
  await page
    .locator(".metadata-tree-object")
    .getByRole("button", { name: "child", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "child", exact: true }),
  ).toBeVisible();
  expect(collectionRequests).toBe(2); // saved repository tree never connects
  await page
    .locator(".workspace-tabs")
    .getByRole("button", { name: "Метаданные", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "child", exact: true }),
  ).not.toBeVisible();
  await expect(page.locator(".metadata-page tbody tr").first()).toBeVisible();
  await page
    .locator(".workspace-tabs")
    .getByRole("button", { name: "child", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "child", exact: true }),
  ).toBeVisible();

  await page
    .getByRole("button", { name: "Закрыть объект child", exact: true })
    .click();

  const snapshots = (await (
    await request.get(`/api/v1/sources/${source}/metadata/snapshots`)
  ).json()) as { id: string }[];
  const snapshots18 = (await (
    await request.get(`/api/v1/sources/${source18}/metadata/snapshots`)
  ).json()) as { id: string }[];
  const objects = (await (
    await request.get(`/api/v1/metadata/snapshots/${snapshots[0].id}/objects`)
  ).json()) as { id: number; name: string; schema: string }[];
  const otherObjects = (await (
    await request.get(`/api/v1/metadata/snapshots/${snapshots18[0].id}/objects`)
  ).json()) as { id: number; name: string; schema: string }[];
  const child = objects.find((o) => o.name === "child")!;
  const otherChild = otherObjects.find((o) => o.name === "child")!;
  const priorDetail = await (
    await request.get(`/api/v1/metadata/snapshots/${snapshots[1].id}`)
  ).json();
  const otherScope = (priorDetail.scope as string[]).find((s) =>
    s.startsWith("other_"),
  )!;
  await page.getByLabel("Снимок метаданных").selectOption(snapshots[1].id);
  await page.getByRole("combobox", { name: /^Схема/ }).selectOption(otherScope);
  await page.getByLabel("Снимок метаданных").selectOption(snapshots[0].id);
  await expect(page.getByRole("combobox", { name: /^Схема/ })).toHaveValue("");
  const compared = await request.post("/api/v1/metadata/compare", {
    data: {
      left: snapshots[0].id,
      right: snapshots18[0].id,
      left_object: child.id,
      right_object: otherChild.id,
    },
  });
  expect(compared.status()).toBe(200);
  expect((await compared.json()).items[0].status).toBe("modified");
  await page.getByLabel("Поиск метаданных", { exact: true }).fill("amount");
  await expect(page.locator(".metadata-page tbody tr")).toHaveCount(1);
  await page.getByLabel("Поиск метаданных", { exact: true }).fill("");
  await page
    .locator(".metadata-page tbody tr")
    .filter({ hasText: "child" })
    .getByRole("button", { name: "Открыть", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "child", exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Columns", exact: true }).click();
  await expect(
    page.locator(".metadata-inspector").getByText("changed", { exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Relationships", exact: true }).click();
  await page.getByRole("button", { name: "Открыть связанный объект" }).click();
  await expect(
    page.getByRole("heading", { name: "Parent Name", exact: true }),
  ).toBeVisible();
  expect(
    await page
      .getByRole("button", { name: "Закрыть объект Parent Name", exact: true })
      .count(),
  ).toBe(1);
  // Reopen the same object without creating duplicate object tabs.
  await page
    .locator(".object-tab")
    .filter({
      has: page.getByRole("button", { name: "Parent Name", exact: true }),
    })
    .getByRole("button", { name: "Parent Name", exact: true })
    .click();
  expect(
    await page
      .getByRole("button", { name: "Закрыть объект Parent Name", exact: true })
      .count(),
  ).toBe(1);
  await page
    .getByRole("button", { name: "Закрыть объект Parent Name", exact: true })
    .click();
  await page
    .locator(".workspace-tabs")
    .getByRole("button", { name: "Метаданные", exact: true })
    .click();
  await page.getByRole("button", { name: "Сравнить", exact: true }).click();
  const comparison = page.getByRole("dialog", { name: "Сравнение метаданных" });
  await comparison
    .getByRole("group", { name: "Левая сторона" })
    .getByLabel("Снимок", { exact: true })
    .selectOption(snapshots[1].id);
  await comparison
    .getByRole("group", { name: "Правая сторона" })
    .getByLabel("Снимок", { exact: true })
    .selectOption(snapshots[0].id);
  await comparison
    .getByRole("button", { name: "Сравнить", exact: true })
    .click();
  await expect(comparison.getByRole("status")).toBeVisible();
  await comparison
    .getByRole("button", { name: "Закрыть", exact: true })
    .click();
  // Sanitized export and explicit sensitive opt-in use real endpoint, never user rows.
  const safeExport = await request.post(
    `/api/v1/metadata/snapshots/${snapshots[0].id}/export`,
    { data: { format: "json" } },
  );
  expect(safeExport.status()).toBe(200);
  expect(await safeExport.text()).not.toContain("Synthetic sensitive comment");
  const sensitiveExport = await request.post(
    `/api/v1/metadata/snapshots/${snapshots[0].id}/export`,
    { data: { format: "json", include_sensitive: true } },
  );
  expect(await sensitiveExport.text()).toContain("Synthetic sensitive comment");
  mkdirSync(out, { recursive: true });
  const shots: string[] = [];
  for (const theme of ["light", "dark"])
    for (const scale of [100, 125, 150]) {
      await page
        .getByRole("navigation", { name: "Основные разделы" })
        .getByRole("button", { name: "Настройки", exact: true })
        .click();
      await page.getByLabel("Тема", { exact: true }).selectOption(theme);
      await page
        .getByLabel("Масштаб интерфейса", { exact: true })
        .selectOption(String(scale));
      await page
        .getByRole("navigation", { name: "Основные разделы" })
        .getByRole("button", { name: "Метаданные", exact: true })
        .click();
      await page.getByLabel("Источник метаданных").selectOption(source);
      await expect(
        page.locator(".metadata-page tbody tr").first(),
      ).toBeVisible();
      async function shot(screen: string) {
        const name = `${theme}-${scale}-${screen}.png`;
        await page.mouse.move(0, 0);
        await page.screenshot({ path: resolve(out, name) });
        shots.push(name);
      }
      await shot("explorer");
      await page
        .locator(".metadata-page tbody tr")
        .filter({ hasText: "child" })
        .getByRole("button", { name: "Открыть", exact: true })
        .click();
      await page.getByRole("tab", { name: "Overview", exact: true }).click();
      await shot("overview");
      for (const [tab, file] of [
        ["Columns", "columns"],
        ["Constraints", "constraints"],
        ["Indexes", "indexes"],
        ["Relationships", "relationships"],
        ["Definition / DDL", "ddl"],
      ]) {
        await page.getByRole("tab", { name: tab, exact: true }).click();
        if (file === "ddl")
          await expect(page.locator(".metadata-inspector pre")).toBeVisible();
        await shot(file);
      }
      await page.getByRole("button", { name: "Экспорт", exact: true }).click();
      await expect(
        page.getByRole("dialog", { name: "Экспорт метаданных" }),
      ).toBeVisible();
      await shot("export");
      await page
        .getByRole("dialog")
        .getByRole("button", { name: "Отмена", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Загрузить / обновить", exact: true })
        .click();
      await expect(scope).toBeVisible({ timeout: 20000 });
      await shot("collection");
      await scope.getByRole("button", { name: "Отмена", exact: true }).click();
      await page
        .getByRole("button", { name: "Закрыть объект child", exact: true })
        .click();
      await page.getByRole("button", { name: "Сравнить", exact: true }).click();
      await shot("comparison");
      await page
        .getByRole("dialog")
        .getByRole("button", { name: "Закрыть", exact: true })
        .click();
    }
  for (const width of [1024, 1280, 1536, 1792, 1920]) {
    await page.setViewportSize({ width, height: width === 1024 ? 768 : 960 });
    await expect(
      page.getByRole("button", { name: "Загрузить / обновить", exact: true }),
    ).toBeVisible();
    await page.screenshot({
      path: resolve(out, `dark-150-responsive-${width}.png`),
    });
    shots.push(`dark-150-responsive-${width}.png`);
  }
  await page.keyboard.press("Control+b");
  await page.keyboard.press("Control+b");
  await page.keyboard.press("Control+j");
  await page.keyboard.press("Control+j");
  const stored = await page.evaluate(() =>
    JSON.stringify({
      local: { ...localStorage },
      session: { ...sessionStorage },
    }),
  );
  expect(stored).not.toMatch(
    /password|fernet|token|Synthetic sensitive comment/,
  );
  expect(errors).toEqual([]);
  writeFileSync(
    resolve("../tests/v03/browser-summary.json"),
    JSON.stringify(
      {
        status: "PASS",
        realBackend: true,
        crossSourceComparison: true,
        collectionRequests,
        screenshots: shots,
        viewports: [1024, 1280, 1440, 1536, 1792, 1920],
        themes: ["light", "dark"],
        scales: [100, 125, 150],
        consoleErrors: errors,
      },
      null,
      2,
    ),
  );
});
