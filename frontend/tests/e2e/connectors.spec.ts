import { test, expect } from "@playwright/test";
import { readFileSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
const fixture = JSON.parse(
  readFileSync(process.env.DFM_CONNECTOR_FIXTURE!, "utf8"),
);
const out = process.env.DFM_CONNECTOR_SCREENSHOTS!;
test("real connector catalog, checks, offline datasets and cross-platform publication", async ({
  page,
  request,
}) => {
  mkdirSync(out, { recursive: true });
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.setViewportSize({ width: 1536, height: 1100 });
  await page.goto("/connectors");
  await expect(
    page.getByRole("heading", { name: "Коннекторы", exact: true }),
  ).toBeVisible();
  for (const item of fixture.connections) {
    await page.getByLabel("Активное подключение").selectOption(item.id);
    await page
      .getByRole("button", { name: "Проверить подключение", exact: true })
      .click();
    await expect(page.getByRole("status")).toHaveText(
      "Подключение установлено",
      { timeout: 60000 },
    );
    if (item.connector !== "postgresql") {
      await page
        .getByRole("button", { name: "Обнаружить Dataset", exact: true })
        .click();
      await expect(page.locator(".connector-json")).toBeVisible();
      await page
        .getByLabel("Имя таблицы / object key / новый dataset prefix")
        .fill(item.dataset);
      if (item.connector === "s3")
        await page
          .getByLabel("Формат", { exact: true })
          .selectOption("parquet");
      await page
        .getByRole("button", { name: "Сохранить снимок Dataset" })
        .click();
      await expect(page.getByRole("status")).toHaveText(
        "Неизменяемый снимок сохранён",
        { timeout: 60000 },
      );
      await expect(page.locator("table tbody tr").first()).toBeVisible();
    }
  }
  // Re-run the saved PG+ClickHouse Join -> MinIO version through explicit UI.
  await page.goto("/pipelines/" + fixture.pipeline);
  await page
    .getByRole("button", { name: "Подготовить запуск", exact: true })
    .click();
  await expect(
    page.getByText("Запись разрешена", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Проверить готовность", exact: true })
    .click();
  await page.waitForURL(/\/execution\/[a-f0-9-]+$/);
  const run = page.url().split("/").pop()!;
  await expect(
    page.getByRole("button", { name: "Запустить ETL…" }),
  ).toBeEnabled({ timeout: 60000 });
  await page.getByRole("button", { name: "Запустить ETL…" }).click();
  await page
    .getByRole("button", { name: "Подтверждаю: запустить ETL" })
    .click();
  await expect(
    page.locator(".page-heading").getByText("Завершён", { exact: true }),
  ).toBeVisible({ timeout: 60000 });
  const targets = await (
    await request.get(`/api/v1/execution/runs/${run}/targets`)
  ).json();
  expect(targets[0].state).toBe("PUBLISHED");
  expect(targets[0].effects.strategy).toBe("manifest_publication");
  writeFileSync(fixture.result, JSON.stringify({ run, targets }));
  for (const theme of ["light", "dark"])
    for (const scale of [100, 125, 150]) {
      await page.goto("/settings");
      await page.getByLabel("Тема", { exact: true }).selectOption(theme);
      await page
        .getByLabel("Масштаб интерфейса", { exact: true })
        .selectOption(String(scale));
      await page.getByLabel("Показывать результаты", { exact: true }).uncheck();
      await page
        .getByLabel("Показывать Explorer", { exact: true })
        .setChecked(scale === 100);
      await page.goto("/connectors");
      await expect(
        page.getByRole("heading", { name: "Коннекторы", exact: true }),
      ).toBeVisible();
      await page.screenshot({
        path: path.join(out, `${theme}-${scale}-catalog.png`),
      });
      for (const connector of ["postgresql", "clickhouse", "s3"]) {
        const name =
          connector === "postgresql"
            ? "PostgreSQL"
            : connector === "clickhouse"
              ? "ClickHouse"
              : "S3-compatible Object Storage";
        await page
          .getByRole("button", {
            name: "Создать подключение " + name,
            exact: true,
          })
          .click();
        // Screenshots contain empty credential fields only.
        await page.locator(".connector-form").first().scrollIntoViewIfNeeded();
        await page.screenshot({
          path: path.join(out, `${theme}-${scale}-${connector}-form.png`),
        });
        const save = page
          .locator(".connector-form")
          .first()
          .getByRole("button", { name: "Сохранить подключение", exact: true });
        await save.scrollIntoViewIfNeeded();
        await expect(save).toBeVisible();
        await page.screenshot({
          path: path.join(
            out,
            `${theme}-${scale}-${connector}-form-bottom.png`,
          ),
        });
        await page.getByRole("button", { name: "Отмена", exact: true }).click();
      }
      await page.goto("/execution/" + run);
      await page
        .getByRole("navigation", { name: "Разделы запуска" })
        .getByRole("button", { name: "Целевые транзакции", exact: true })
        .click();
      await expect(
        page.locator("td").filter({ hasText: "manifest_publication" }).first(),
      ).toBeVisible();
      await page.screenshot({
        path: path.join(out, `${theme}-${scale}-publication.png`),
      });
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 2,
        ),
      ).toBe(true);
    }
  expect(errors).toEqual([]);
});
