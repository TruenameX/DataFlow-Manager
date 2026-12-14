// The static UI fixture never opens sockets. Live mode requires the dedicated synthetic preview.
import { chromium, expect } from "@playwright/test";
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { randomUUID } from "node:crypto";

const fixture = process.argv.includes("--fixture");
const baseURL = fixture ? "http://127.0.0.1:49161" : process.env.DFM_E2E_URL;
const root = fixture ? "preview" : process.env.DFM_TEST_ROOT;
if (
  !/^http:\/\/127\.0\.0\.1:\d+$/.test(baseURL) ||
  !root ||
  (!fixture && process.env.DFM_SYNTHETIC_PREVIEW !== "v054")
)
  throw Error("Synthetic loopback preview required");
const out = fixture ? "test-results/storage" : "../tests/v054/screenshots";
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  args: ["--disable-crash-reporter"],
});
const result = {
  profile: fixture ? "static UI fixture" : "synthetic live HTTP",
  screenshots: [],
  checks: [],
};
const errors = [];
const button = (p, name) => p.getByRole("button", { name, exact: true });
const field = (p, name) => p.getByLabel(name, { exact: true });
const name = "Browser · " + randomUUID();
const storage = {
  connector_id: "local_fs",
  name: "Local File System",
  category: "file",
  status: "available",
  driver_available: true,
  supported_versions: ["macOS"],
  authentication_methods: ["none"],
  configuration_schema: {
    properties: { root: { type: "string" } },
    required: ["root"],
  },
  authentication_schema: { properties: {} },
  capabilities: {},
  limitations: [],
};
const connections = [];
const snapshots = [];
const entries = [
  "year=2026",
  "orders.csv",
  "shipments.csv",
  "sales.xlsx",
  "inventory.parquet",
  "events.jsonl",
  "customers.avro",
  "accounts.orc",
  "metrics.json",
];
async function intercept(route) {
  const req = route.request(),
    url = new URL(req.url()),
    path = url.pathname;
  if (url.origin !== baseURL) return route.abort();
  if (path.startsWith("/assets/") && /^\/assets\/[\w.-]+\.(css|js)$/.test(path))
    return route.fulfill({ path: "dist" + path });
  if (path === "/health") return route.fulfill({ json: { status: "ok" } });
  if (!path.startsWith("/api/"))
    return route.fulfill({ path: "dist/index.html" });
  const body = req.postDataJSON();
  let json = [];
  if (path.endsWith("/connectors")) json = [storage];
  if (path.endsWith("/connections")) {
    if (body)
      connections.push({ ...body, source_id: "fixture", revision: "1" });
    json = body ? connections.at(-1) : connections;
  }
  if (path.endsWith("/check")) json = { status: "success" };
  if (path.endsWith("/discover"))
    json = {
      items: entries.map((path, i) => ({
        path,
        directory: !i,
        size: i * 12915,
        mtime: 1797120000,
      })),
    };
  if (path.endsWith("/preview")) json = { rows: [{ id: "synthetic-canary" }] };
  if (path.endsWith("/sheets")) json = { sheets: ["Orders", "Inventory"] };
  if (path.endsWith("/metadata")) {
    json = {
      id: "sample",
      collected_at: new Date().toISOString(),
      completeness: "complete",
    };
    snapshots.push(json);
  }
  if (path.endsWith("/snapshots")) json = snapshots;
  if (path.endsWith("/sample"))
    json = {
      payload: {
        objects: [
          {
            name: "orders.csv",
            kind: "files",
            format: "csv",
            columns: [{ name: "id", data_type: "integer", nullable: false }],
          },
        ],
      },
    };
  return route.fulfill({ json });
}
const remoteMode = !fixture && process.env.DFM_REMOTE_E2E === "1";
let phase = "startup";

async function checkRemote(page) {
  phase = "fixture-input";
  const profiles = JSON.parse(readFileSync(0, "utf8"));
  const descriptors = await (
    await page.request.get("/api/v1/connectors")
  ).json();
  for (const id of ["sftp", "hdfs", "s3"]) {
    phase = id + "-form";
    const { config, auth, folder } = profiles[id];
    const descriptor = descriptors.find((c) => c.connector_id === id);
    await page.goto("/connectors");
    await button(page, "Создать подключение " + descriptor.name).click();
    const form = page.locator("form.connector-form").first();
    await form
      .locator('[name="name"]')
      .fill("Browser " + id + " " + randomUUID());
    for (const [key, value] of Object.entries(config)) {
      if (value == null || key === "tls") continue;
      if (!/^[a-z_]+$/.test(key)) throw Error();
      const input = form.locator('[name="config-' + key + '"]');
      if (await input.evaluate((e) => e.tagName === "SELECT"))
        await input.selectOption(String(value));
      else
        await input.fill(
          Array.isArray(value) ? value.join("\n") : String(value),
        );
    }
    if (id === "s3" && auth.session_token)
      await form
        .getByRole("combobox", { name: "Аутентификация" })
        .selectOption("session_token");
    phase = id + "-credentials";
    const allowed =
      id === "s3"
        ? ["access_key", "secret_key", "session_token"]
        : ["username", "password"];
    for (const key of allowed) {
      if (auth[key])
        await form.locator('[name="auth-' + key + '"]').fill(auth[key]);
    }
    const saved = page.waitForResponse(
      (r) =>
        r.url().endsWith("/connections") && r.request().method() === "POST",
    );
    await button(form, "Сохранить подключение").click();
    const response = await (await saved).json();
    if (!response.source_id) throw Error();
    const secrets = allowed
      .map((k) => auth[k])
      .filter((v) => v && v.length >= 12);
    if (secrets.some((v) => JSON.stringify(response).includes(v)))
      throw Error();
    phase = id + "-check";
    await expect(
      page.getByRole("combobox", { name: "Активное подключение", exact: true }),
    ).toHaveValue(response.source_id);
    await button(page, "Проверить подключение").click();
    await expect(page.getByRole("status")).toHaveText(
      "Подключение установлено",
      { timeout: 30000 },
    );
    phase = id + "-listing";
    const explorer = field(page, "Storage Explorer");
    await button(explorer, "Открыть каталог").click();
    const prefix = folder.replace(/\/$/, "") + "/";
    if (id !== "s3" || config.prefixes?.[0] !== prefix)
      await button(explorer, folder.replace(/\/$/, "")).click();
    await field(explorer, prefix + "people.csv").check();
    phase = id + "-preview";
    await button(explorer, "Preview Data").click();
    await expect(field(explorer, "Предпросмотр данных")).toBeVisible({
      timeout: 30000,
    });
    await button(explorer, "Закрыть просмотр").click();
    phase = id + "-snapshot";
    await button(explorer, "Создать снимок Dataset").click();
    await expect(field(page, "Offline Object Inspector")).toBeVisible({
      timeout: 30000,
    });
    const persisted = await page.evaluate(() =>
      JSON.stringify([localStorage, sessionStorage]),
    );
    if (secrets.some((v) => persisted.includes(v))) throw Error();
    result.checks.push(id + " create, check, listing, CSV preview, snapshot");
  }
}

const page = await browser.newPage({
  baseURL,
  viewport: { width: 1536, height: 960 },
  deviceScaleFactor: 2,
});
if (fixture) await page.route("**/*", intercept);
page.setDefaultTimeout(15000);
page.on("pageerror", () => errors.push("pageerror"));
try {
  await page.goto("/connectors");
  const descriptor = fixture
    ? storage
    : (await (await page.request.get("/api/v1/connectors")).json()).find(
        (c) => c.connector_id === "local_fs",
      );
  await button(page, "Создать подключение " + descriptor.name).click();
  const form = page.locator("form.connector-form").first();
  await form.locator('[name="name"]').fill(name);
  await form.locator('[name="config-root"]').fill(root);
  const posted = page.waitForResponse(
    (r) => r.url().endsWith("/connections") && r.request().method() === "POST",
  );
  await button(form, "Сохранить подключение").click();
  const created = await (await posted).json();
  expect(!!created.source_id).toBe(true);
  await button(page, "Проверить подключение").click();
  await expect(page.getByRole("status")).toHaveText("Подключение установлено", {
    timeout: 30000,
  });
  result.checks.push("Local FS create and check");
  const explorer = field(page, "Storage Explorer");
  await button(explorer, "Открыть каталог").click();
  const first = explorer.getByRole("checkbox", { name: /\.csv$/i }).first();
  await first.check();
  await button(explorer, "Preview Data").click();
  await expect(field(page, "Предпросмотр данных")).toBeVisible({
    timeout: 30000,
  });
  await button(explorer, "Закрыть просмотр").click();
  await button(explorer, "Создать снимок Dataset").click();
  await expect(field(page, "Offline Object Inspector")).toBeVisible({
    timeout: 30000,
  });
  result.checks.push("CSV preview and offline snapshot");
  if (fixture || root === "demo") {
    const csv2 = explorer.getByRole("checkbox", { name: /\.csv$/i }).nth(1);
    await csv2.check();
    await expect(explorer.getByText("Выбрано файлов · 2")).toBeVisible();
    await first.uncheck();
    await csv2.uncheck();
    await explorer
      .getByRole("checkbox", { name: /\.xlsx$/i })
      .first()
      .check();
    await button(explorer, "Прочитать список листов").click();
    await explorer
      .locator('select[name="sheet"]')
      .selectOption(fixture ? "Inventory" : { index: 0 });
    result.checks.push("multiple files and workbook sheet");
  }
  if (!fixture && root === "demo") {
    await explorer
      .getByRole("checkbox", { name: /\.xlsx$/i })
      .first()
      .uncheck();
    await button(explorer, "partitioned").click();
    await button(explorer, "year=2026").click();
    await field(explorer, "partitioned/year=2026/part.parquet").check();
    await explorer.locator('input[name="filters"]').fill('{"year":"2026"}');
    await button(explorer, "Preview Data").click();
    await expect(field(page, "Предпросмотр данных")).toBeVisible({
      timeout: 30000,
    });
    await button(explorer, "Закрыть просмотр").click();
    await explorer
      .getByRole("combobox", { name: "Роль Dataset" })
      .selectOption("target");
    await explorer
      .locator('input[name="destination"]')
      .fill("browser-" + randomUUID() + "/");
    await explorer
      .locator('textarea[name="columns"]')
      .fill(
        '[{"name":"id","data_type":"bigint"},{"name":"name","data_type":"text"}]',
      );
    await explorer.locator('input[name="rowsPerFile"]').fill("2");
    await button(explorer, "Сохранить назначение").click();
    await expect(explorer.getByText("Снимок Dataset сохранён")).toBeVisible({
      timeout: 30000,
    });
    result.checks.push("partition filter preview and target snapshot");
  }
  if (remoteMode) {
    phase = "denied-traversal";
    await explorer.locator('input[name="destination"]').fill("../denied/");
    const refused = page.waitForResponse(
      (r) => r.url().endsWith("/metadata") && r.request().method() === "POST",
    );
    await button(explorer, "Сохранить назначение").click();
    const response = await refused;
    const data = await response.json();
    if (
      data.id ||
      !(
        (data.status === "failed" &&
          data.error_category === "invalid_configuration") ||
        [400, 422].includes(response.status())
      )
    )
      throw Error();
    result.checks.push("invalid path denied by API");
    await checkRemote(page);
  }
  if (!fixture && process.env.DFM_TEST_PIPELINE) {
    phase = "designer";
    const id = process.env.DFM_TEST_PIPELINE;
    if (!/^[a-f0-9-]{36}$/.test(id)) throw Error("invalid pipeline id");
    const original = await (await page.request.get("/api/v1/pipelines/" + id)).json();
    await page.goto("/pipelines");
    const row = page.getByRole("row").filter({
      has: button(page, original.name),
    });
    const duplicated = page.waitForResponse(
      (r) => r.url().endsWith("/" + id + "/duplicate") && r.request().method() === "POST",
    );
    await button(row, "Дублировать").click();
    const copy = await (await duplicated).json();
    expect(copy.id !== id && !!copy.id).toBe(true);
    await page.waitForURL("/pipelines/" + copy.id);
    await expect(page.locator(".react-flow__node").first()).toBeVisible();
    await expect(page.locator(".pipeline-palette")).toBeVisible();
    phase = "file-target";
    await page.locator('.react-flow__node[data-id="target"]').click();
    await field(page, "Режим загрузки").selectOption("create");
    const version = page.waitForResponse(
      (r) => r.url().endsWith("/" + copy.id + "/versions") && r.request().method() === "POST",
    );
    await button(page, "Сохранить версию").click();
    expect((await version).ok()).toBe(true);
    result.checks.push("new pipeline by duplicate, configure file target and save version in Designer");
    phase = "prepare";
    await button(page, "Подготовить запуск").click();
    await expect(
      button(page, "Разрешить назначение…")
        .or(page.getByText("Запись разрешена", { exact: true }))
        .first(),
    ).toBeVisible();
    if (await button(page, "Разрешить назначение…").isVisible()) {
      await button(page, "Разрешить назначение…").click();
      await button(page, "Разрешить создание файлов").click();
    }
    await expect(
      page.getByText("Запись разрешена", { exact: true }),
    ).toBeVisible();
    await button(page, "Проверить готовность").click();
    await page.waitForURL(/\/execution\/[a-f0-9-]+$/);
    const run = page.url().split("/").at(-1);
    await button(page, "Запустить ETL…").click();
    await button(page, "Подтверждаю: запустить ETL").click();
    await expect(
      page.locator(".page-heading").getByText("Завершён", { exact: true }),
    ).toBeVisible({ timeout: 60000 });
    await button(page, "Целевые транзакции").click();
    const targets = await (
      await page.request.get("/api/v1/execution/runs/" + run + "/targets")
    ).json();
    expect(
      targets.length > 0 &&
        targets.every((target) => target.state === "PUBLISHED"),
    ).toBe(true);
    result.run = run;
    result.checks.push("explicit start, publication, target history");
  }
  phase = "capture";
  for (const theme of ["light", "dark"])
    for (const scale of [100, 125, 150]) {
      await page.goto("/settings");
      await field(page, "Тема").selectOption(theme);
      await field(page, "Масштаб интерфейса").selectOption(String(scale));
      await field(page, "Показывать результаты").uncheck();
      await field(page, "Показывать Explorer").setChecked(scale === 100);
      await page.goto("/connectors");
      await page
        .getByRole("combobox", { name: "Активное подключение", exact: true })
        .selectOption(created.source_id);
      await button(explorer, "Открыть каталог").click();
      await first.check();
      await explorer.locator(".storage-files").evaluate((e) => {
        e.scrollTop = 0;
      });
      await explorer.evaluate((e) => e.scrollIntoView({ block: "start" }));
      expect(
        await explorer.evaluate((e) => e.scrollWidth <= e.clientWidth + 2),
      ).toBe(true);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 2,
        ),
      ).toBe(true);
      const shot = theme + "-" + scale + "-retina.png";
      await page.screenshot({ path: out + "/" + shot });
      result.screenshots.push(shot);
    }
  expect(errors).toEqual([]);
  result.deviceScaleFactor = await page.evaluate(() => devicePixelRatio);
  result.browser = browser.version();
  writeFileSync(
    fixture ? out + "/report.json" : "../tests/v054/browser-results.json",
    JSON.stringify(result, null, 2) + "\n",
  );
  console.log(
    "PASS",
    result.profile,
    result.checks.length,
    result.screenshots.length,
  );
} catch (error) {
  if (!remoteMode) throw error;
  // Never propagate Playwright call logs, DOM contents, or JSON parser errors with credentials.
  console.error("Browser step failed", phase);
  process.exitCode = 1;
} finally {
  await browser.close();
}
