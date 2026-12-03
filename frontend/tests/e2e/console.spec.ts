import { appendFileSync } from "node:fs";
import { test, expect } from "@playwright/test";
import { categories, type CheckCode } from "../../src/api/client";
const password = process.env.DFM_E2E_TARGET_PASSWORD!;
const targetPort = Number(process.env.DFM_E2E_TARGET_PORT);
const stamp = Date.now();
const name = process.env.DFM_E2E_SOURCE_NAME ?? `Browser ${stamp}`;
test("real PostgreSQL workspace, credentials, security and screenshots", async ({
  page,
  request,
}) => {
  test.skip(
    !process.env.DFM_E2E_URL,
    "Requires attested isolated live harness",
  );
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  let checks = 0;
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/check")) checks++;
  });
  const created: string[] = [];
  try {
    console.log("E2E phase dashboard");
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: "Обзор рабочей среды" }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: "Добавить источник", exact: false })
      .click();
    await expect(
      page.getByRole("heading", { name: "Новый источник" }),
    ).toBeVisible();
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(page.getByText("Обязательное поле").first()).toBeVisible();
    await page.getByLabel("Название", { exact: true }).fill(name);
    await page.getByLabel("Host", { exact: true }).fill("127.0.0.1");
    await page.getByLabel("Port", { exact: true }).fill(String(targetPort));
    await page.getByLabel("Database", { exact: true }).fill("postgres");
    await page.getByLabel("Username", { exact: true }).fill("spike003");
    await page.getByLabel("Пароль", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name, exact: true }),
    ).toBeVisible();
    const id = page.url().split("/").pop()!;
    created.push(id);
    if (process.env.DFM_E2E_LEDGER)
      appendFileSync(
        process.env.DFM_E2E_LEDGER,
        JSON.stringify({ id, name }) + "\n",
        { mode: 0o600 },
      );
    expect(checks).toBe(0);
    expect(await page.locator("input[type=password]").count()).toBe(0);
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
    await page
      .getByRole("button", { name: `Закрыть вкладку ${name}`, exact: true })
      .click();
    await expect(
      page.getByRole("dialog", { name: "Несохранённые изменения" }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: "Продолжить редактирование", exact: true })
      .click();
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    await expect(
      page
        .locator(".check-summary")
        .getByText("Результат устарел", { exact: true }),
    ).toBeVisible();
    await page
      .getByRole("button", {
        name: `Редактировать ${name} edited`,
        exact: true,
      })
      .click();
    await page.getByLabel("Изменить пароль", { exact: true }).check();
    await page
      .getByLabel("Пароль", { exact: true })
      .fill("wrong-synthetic-password");
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    const failedReply = page.waitForResponse(
      (r) => r.request().method() === "POST" && r.url().endsWith("/check"),
    );
    await page
      .getByRole("button", { name: "Проверить подключение", exact: true })
      .click();
    const outcome = await (await failedReply).json();
    expect(outcome.status).toBe("failed");
    expect(["authentication_error", "unknown_error"]).toContain(
      outcome.error_category,
    );
    await expect(
      page
        .locator(".check-summary")
        .getByText(categories[outcome.error_category as CheckCode], {
          exact: true,
        }),
    ).toBeVisible();
    expect(checks).toBe(2);
    console.log("E2E phase credentials checked");
    const storage = await page.evaluate(() =>
      JSON.stringify({
        local: { ...localStorage },
        session: { ...sessionStorage },
      }),
    );
    expect(storage.includes(password)).toBe(false);
    expect(storage.includes("wrong-synthetic-password")).toBe(false);
    await page
      .getByRole("button", { name: `Удалить ${name} edited`, exact: true })
      .click();
    await page.getByRole("button", { name: "Отмена", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    console.log("E2E phase preferences");
    await page
      .getByRole("button", { name: "Настройки", exact: true })
      .first()
      .click();
    await page.getByLabel("Тема", { exact: true }).selectOption("dark");
    await page.getByLabel("Плотность", { exact: true }).selectOption("compact");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(page.getByLabel("Плотность", { exact: true })).toHaveValue(
      "compact",
    );
    await page
      .getByLabel("Плотность", { exact: true })
      .selectOption("standard");
    // All principal screens in both themes and desktop viewport profiles. Forms are empty.
    console.log("E2E phase screenshots");
    if (!process.env.DFM_E2E_SKIP_SCREENSHOTS) {
      for (const theme of ["light", "dark"]) {
        await page.goto("/settings");
        await page.getByLabel("Тема", { exact: true }).selectOption(theme);
        for (const size of [
          { width: 1920, height: 1080 },
          { width: 1440, height: 900 },
          { width: 1280, height: 800 },
          { width: 1024, height: 800 },
        ]) {
          await page.setViewportSize(size);
          for (const [screen, path] of [
            ["dashboard", "/"],
            ["catalog", "/sources"],
            ["detail", `/sources/${id}`],
            ["settings", "/settings"],
            ["create", "/sources/new"],
            ["edit", `/sources/${id}`],
            ["check", `/sources/${id}`],
          ]) {
            await page.goto(path);
            await expect(page.locator("h1")).toBeVisible();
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
            if (screen === "catalog")
              await expect(page.getByLabel("Поиск в каталоге")).toBeVisible();
            if (screen === "catalog")
              await expect(page.locator("tbody tr").first()).toBeVisible();
            await page.screenshot({
              path: `../tests/v02/screenshots/${theme}-${size.width}-${screen}.png`,
            });
          }
        }
      }
    }
    console.log("E2E phase search panels");
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/sources");
    await page.getByLabel("Поиск в каталоге").fill(name);
    await expect(page.locator("tbody tr")).toHaveCount(1);
    await page.getByLabel("Фильтр проверок").selectOption("unchecked");
    await expect(page.locator("tbody tr")).toHaveCount(1); // reload clears session check history
    await page.getByRole("button", { name: "Название", exact: false }).click();
    // keyboard/panels; separators expose keyboard resizing and persist changes
    if (
      !(await page
        .getByRole("separator", { name: "Ширина Explorer" })
        .isVisible())
    )
      await page
        .getByRole("button", { name: "Переключить Explorer", exact: true })
        .click();
    await expect(
      page.getByRole("separator", { name: "Ширина Explorer" }),
    ).toBeVisible();
    await page.getByRole("separator", { name: "Ширина Explorer" }).focus();
    await page.keyboard.press("ArrowRight");
    const widthHandle = page.getByRole("separator", {
      name: "Ширина Explorer",
    });
    const beforeWidth = Number(await widthHandle.getAttribute("aria-valuenow"));
    const box = await widthHandle.boundingBox();
    expect(box).not.toBeNull();
    await page.mouse.move(box!.x + 2, box!.y + 80);
    await page.mouse.down();
    await page.mouse.move(box!.x + 22, box!.y + 80);
    await page.mouse.up();
    await expect(widthHandle).toHaveAttribute(
      "aria-valuenow",
      String(beforeWidth + 20),
    );
    await page.getByLabel("Поиск в каталоге").blur();
    await page.keyboard.press("Control+j");
    await expect(
      page.getByRole("region", { name: "Результаты операций" }),
    ).toBeVisible();
    await page.getByRole("separator", { name: "Высота Output Panel" }).focus();
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("Control+k");
    await expect(page.getByLabel("Быстрый поиск источников")).toBeFocused();
    await page.keyboard.press("Escape");
    await page.goto(`/sources/${id}`);
    await page
      .getByRole("button", {
        name: `Редактировать ${name} edited`,
        exact: true,
      })
      .click();
    await page.getByLabel("Host", { exact: true }).fill("localhost");
    await page.getByRole("button", { name: "Сохранить", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: name + " edited", exact: true }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: "Проверить подключение", exact: true })
      .click();
    await expect(
      page
        .locator(".check-summary")
        .getByText("Запрещено политикой", { exact: true }),
    ).toBeVisible();
    await page.getByLabel("Фильтр операций").selectOption("error");
    await expect(page.getByRole("log")).toContainText("network_policy_denied");
    await page
      .getByRole("button", { name: "Максимизировать результаты", exact: true })
      .click();
    await expect(page.locator(".workspace")).toBeHidden();
    await page
      .getByRole("button", { name: "Максимизировать результаты", exact: true })
      .click();
    await expect(page.locator(".workspace")).toBeVisible();
    await page
      .getByRole("button", { name: "Очистить операции", exact: true })
      .click();
    await expect(page.getByRole("log")).not.toContainText(
      "network_policy_denied",
    );
    await page
      .getByRole("button", { name: `Удалить ${name} edited`, exact: true })
      .click();
    await page
      .getByRole("button", { name: "Удалить конфигурацию", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Источники данных", exact: true }),
    ).toBeVisible();
    created.splice(0, 1);
    await page.keyboard.press("Control+Alt+n");
    await expect(
      page.getByRole("heading", { name: "Новый источник", exact: true }),
    ).toBeVisible();
    const badHost = await request.get("/health", {
      headers: { Host: "rebinding.attacker.example" },
    });
    expect(badHost.status()).toBe(403);
    const cross = await request.post("/api/v1/sources", {
      headers: { Origin: "https://attacker.example" },
      data: {},
    });
    expect(cross.status()).toBe(403);
    expect(errors).toEqual([]);
  } finally {
    for (const id of created) {
      try {
        await request.delete("/api/v1/sources/" + id, { timeout: 5000 });
      } catch {}
    }
  }
});
