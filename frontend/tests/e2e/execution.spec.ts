import { mkdirSync, writeFileSync, readFileSync } from "node:fs";
import path from "node:path";
import { test, expect, type Page } from "@playwright/test";
const pipeline = process.env.DFM_EXECUTION_PIPELINE!;
const out = process.env.DFM_EXECUTION_SCREENSHOTS!;
test.afterEach(async ({ page }) => {
  if (test.info().title.startsWith("legacy CRUD")) return;
  if (test.info().status !== test.info().expectedStatus) {
    mkdirSync(out, { recursive: true });
    const layout = await page
      .locator(
        ".execution-workspace,.detail-tabs,.detail-tabs button,.table-scroll,.workspace",
      )
      .evaluateAll((elements) =>
        elements.map((e) => {
          const r = e.getBoundingClientRect();
          const s = getComputedStyle(e);
          return {
            tag: e.tagName,
            class: e.className,
            x: r.x,
            y: r.y,
            width: r.width,
            height: r.height,
            scrollLeft: e.scrollLeft,
            scrollWidth: e.scrollWidth,
            display: s.display,
            color: s.color,
            visibility: s.visibility,
            overflow: s.overflow,
            flex: s.flex,
            direction: s.flexDirection,
          };
        }),
      );
    writeFileSync(
      path.join(out, "layout-failure.json"),
      JSON.stringify(layout, null, 2),
    );
    await page.screenshot({ path: path.join(out, "failure.png") });
  }
});

test("legacy CRUD, explicit Check and actual Metadata Collection regression", async ({
  page,
  request,
}) => {
  const fixture = JSON.parse(
    readFileSync(process.env.DFM_EXECUTION_SOURCE_FILE!, "utf8"),
  );
  const name = "Synthetic browser regression " + Date.now();
  let identifier: string | undefined;
  try {
    await page.goto("/sources/new");
    for (const [label, value] of Object.entries({
      Название: name,
      Host: "127.0.0.1",
      Port: String(fixture.port),
      Database: fixture.database,
      Username: fixture.username,
      Пароль: fixture.password,
    }))
      await page.getByLabel(label, { exact: true }).fill(String(value));
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
    identifier = page.url().split("/").pop();
    await page
      .getByRole("button", { name: "Проверить подключение", exact: true })
      .click();
    await expect(page.locator(".check-summary")).toContainText(
      "Подключение установлено",
    );
    const collected = await request.post(
      `/api/v1/sources/${identifier}/metadata/collections`,
      { data: { schemas: ["etl"] } },
    );
    expect(collected.status()).toBe(202);
    const job = await collected.json();
    let snapshot: string | undefined;
    await expect(async () => {
      const result = await (
        await request.get("/api/v1/metadata/jobs/" + job.id)
      ).json();
      expect(result.status).toBe("succeeded");
      snapshot = result.result.id;
    }).toPass({ timeout: 60000 });
    const objects = await (
      await request.get(
        `/api/v1/metadata/snapshots/${snapshot}/objects?limit=100`,
      )
    ).json();
    expect(objects.some((o: { name: string }) => o.name === "a")).toBe(true);
    await page
      .getByRole("button", { name: `Редактировать ${name}`, exact: true })
      .click();
    await page.getByLabel("Название", { exact: true }).fill(name + " edited");
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    const stored = await page.evaluate(() =>
      JSON.stringify({
        local: { ...localStorage },
        session: { ...sessionStorage },
      }),
    );
    expect(stored.includes(fixture.password)).toBe(false);
    await page
      .getByRole("button", { name: `Удалить ${name} edited`, exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Отмена", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: `Удалить ${name} edited`, exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Удалить конфигурацию", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).not.toBeVisible();
  } finally {
    if (identifier) await request.delete("/api/v1/sources/" + identifier);
    fixture.password = "";
  }
});

async function appearance(page: Page, theme: string, scale: number) {
  await page.goto("/settings");
  await page.getByLabel("Тема", { exact: true }).selectOption(theme);
  await page
    .getByLabel("Масштаб интерфейса", { exact: true })
    .selectOption(String(scale));
  await page.getByLabel("Плотность", { exact: true }).selectOption("standard");
  await page.getByLabel("Показывать результаты", { exact: true }).uncheck();
  await page
    .getByLabel("Показывать Explorer", { exact: true })
    .setChecked(scale === 100);
}
test("real explicit cross-source ETL, persisted outcomes and execution visual matrix", async ({
  page,
  request,
  browser,
}) => {
  expect(process.env.DFM_E2E_URL).toBeTruthy();
  expect(pipeline).toBeTruthy();
  mkdirSync(out, { recursive: true });
  const errors: string[] = [];
  let starts = 0;
  let checks = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (r.method() === "POST" && /\/runs\/[^/]+\/start$/.test(r.url()))
      starts++;
    if (r.method() === "POST" && r.url().endsWith("/check")) checks++;
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await appearance(page, "light", 125);
  await page.goto("/pipelines/" + pipeline);
  await expect(
    page.getByRole("button", { name: "Подготовить запуск", exact: true }),
  ).toBeVisible();
  expect(starts).toBe(0);
  await page
    .getByRole("button", { name: "Подготовить запуск", exact: true })
    .click();
  await expect(
    page.getByRole("dialog", { name: "Подготовка сохранённой версии" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Разрешить назначение…" }),
  ).toBeEnabled();
  await page.screenshot({
    path: path.join(out, "light-125-prepare-default-deny.png"),
  });
  await page.getByRole("button", { name: "Разрешить назначение…" }).click();
  await page.screenshot({
    path: path.join(out, "light-125-grant-confirm.png"),
  });
  await page
    .getByRole("button", { name: "Разрешить запись в эту таблицу" })
    .click();
  await expect(
    page.getByText("Запись разрешена", { exact: true }),
  ).toBeVisible();
  expect(starts).toBe(0);
  await page
    .getByRole("button", { name: "Проверить готовность", exact: true })
    .click();
  await page.waitForURL(/\/execution\/[a-f0-9-]+$/);
  const run = page.url().split("/").pop()!;
  await expect(
    page.getByRole("button", { name: "Запустить ETL…" }),
  ).toBeEnabled({ timeout: 30000 });
  expect(starts).toBe(0);
  await page.getByRole("button", { name: "Запустить ETL…" }).click();
  await page.screenshot({
    path: path.join(out, "light-125-start-confirm.png"),
  });
  await page.getByRole("button", { name: "Вернуться", exact: true }).click();
  expect(starts).toBe(0);
  await page.getByRole("button", { name: "Запустить ETL…" }).click();
  await page
    .getByRole("button", { name: "Подтверждаю: запустить ETL" })
    .click();
  await expect(
    page.locator(".page-heading").getByText("Завершён", { exact: true }),
  ).toBeVisible({ timeout: 60000 });
  expect(starts).toBe(1);
  expect(checks).toBe(0);
  const response = await request.get("/api/v1/execution/runs/" + run);
  expect(response.ok()).toBe(true);
  const record = await response.json();
  expect(record.metrics.rows_committed).toBe(2);
  expect(record.cleanup_confirmed).toBe(true);
  expect(JSON.stringify(record)).not.toMatch(
    /fernet|password|ciphertext|SELECT |INSERT |"parameters"/i,
  );
  for (const theme of ["light", "dark"])
    for (const scale of [100, 125, 150]) {
      await appearance(page, theme, scale);
      await page.goto("/execution/" + run);
      for (const section of [
        "Обзор",
        "Граф выполнения",
        "Узлы",
        "Метрики",
        "События",
        "Физический план",
        "Целевые транзакции",
      ]) {
        await page
          .getByRole("navigation", { name: "Разделы запуска" })
          .getByRole("button", { name: section, exact: true })
          .click();
        if (section === "Граф выполнения") {
          await expect(page.locator(".execution-stage").first()).toBeVisible();
          expect(
            (await page.locator(".execution-stage").first().boundingBox())!
              .width,
          ).toBeGreaterThan(200);
        }
        if (section === "События")
          await expect(page.locator("tbody tr").first()).toBeVisible();
        await page.screenshot({
          path: path.join(
            out,
            `${theme}-${scale}-${["Обзор", "Граф выполнения", "Узлы", "Метрики", "События", "Физический план", "Целевые транзакции"].indexOf(section)}.png`,
          ),
        });
        expect(
          await page.evaluate(
            () =>
              document.documentElement.scrollWidth <= innerWidth + 1 &&
              document.documentElement.scrollHeight <= innerHeight + 1,
          ),
        ).toBe(true);
      }
      await page.goto("/execution");
      await expect(
        page.getByRole("button", { name: run.slice(0, 8), exact: true }),
      ).toBeVisible();
      await page.screenshot({
        path: path.join(out, `${theme}-${scale}-catalog.png`),
      });
    }
  for (const viewport of [
    { width: 1024, height: 768 },
    { width: 1280, height: 800 },
    { width: 1536, height: 960 },
    { width: 1792, height: 1120 },
    { width: 1920, height: 1080 },
  ]) {
    await page.setViewportSize(viewport);
    await appearance(page, "dark", 150);
    await page.goto("/execution/" + run);
    await page
      .getByRole("navigation", { name: "Разделы запуска" })
      .getByRole("button", { name: "Целевые транзакции", exact: true })
      .click();
    await page.screenshot({
      path: path.join(out, `responsive-${viewport.width}-150.png`),
    });
    expect(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth + 1 &&
          document.documentElement.scrollHeight <= innerHeight + 1,
      ),
    ).toBe(true);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await appearance(page, "dark", 125);
  await page.goto("/execution/" + run);
  await expect(
    page.getByRole("heading", { name: "Synthetic sales ETL", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("heading", { name: "Synthetic sales ETL", exact: true })
    .click();
  await page.keyboard.press("Control+j");
  await expect(
    page.getByRole("region", { name: "Результаты операций" }),
  ).toBeVisible();
  await page.getByRole("separator", { name: "Высота Output Panel" }).focus();
  await page.keyboard.press("ArrowUp");
  await page.screenshot({
    path: path.join(out, "dark-125-output-keyboard.png"),
  });
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Synthetic sales ETL", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => localStorage.getItem("dfm-ui-v2")),
  ).toContain("125");
  const hi = await browser.newContext({
    viewport: { width: 1536, height: 960 },
    deviceScaleFactor: 2,
  });
  try {
    const retina = await hi.newPage();
    await retina.goto(process.env.DFM_E2E_URL! + "/execution/" + run);
    await expect(
      retina.getByRole("heading", { name: "Synthetic sales ETL", exact: true }),
    ).toBeVisible();
    await retina.screenshot({ path: path.join(out, "retina-1536-100.png") });
  } finally {
    await hi.close();
  }
  expect(errors).toEqual([]);
  expect(starts).toBe(1);
  expect(checks).toBe(0);
  writeFileSync(
    path.join(out, "manifest.json"),
    JSON.stringify(
      {
        run_id: run,
        pipeline,
        starts,
        checks,
        console_errors: errors,
        themes: ["light", "dark"],
        scales: [100, 125, 150],
        actual_records_checked_by_harness: true,
      },
      null,
      2,
    ),
  );
});
