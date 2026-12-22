// Production frontend bundled in memory. All API traffic is intercepted before network access.
import { build } from "vite";
import { chromium, expect } from "@playwright/test";
import { writeFileSync, mkdirSync } from "node:fs";
import assert from "node:assert/strict";
const out = await build({ logLevel: "error", build: { write: false } });
const assets = new Map(
  [out]
    .flat()
    .flatMap((b) =>
      b.output.map((a) => [
        "/" + a.fileName,
        a.type === "chunk" ? a.code : a.source,
      ]),
    ),
);
const origin = "http://127.0.0.1:49161";
const source = "10000000-0000-4000-8000-000000000001";
const ids = ["20000000", "30000000", "40000000"].map(
  (i) => i + "-0000-4000-8000-000000000001",
);
const profile = {
  connector_id: "hdfs",
  name: "HDFS",
  category: "file",
  status: "available",
  driver_available: true,
  supported_versions: ["3.4.1"],
  available_formats: ["parquet"],
  authentication_methods: ["password"],
  configuration_schema: { properties: {} },
  authentication_schema: { properties: {} },
  capabilities: {},
  limitations: [],
};
const snapshots = ids.map((id, i) => ({
  id,
  source_id: source,
  source_revision: "1",
  collected_at: new Date(2026, 1, 6 - i).toISOString(),
  completeness: "visible_only",
}));
const columns = [{ name: "id", data_type: "bigint", nullable: false }];
const file = { size: 123, file_id: "321", mtime: 172321 };
const object = {
  name: "orders",
  kind: "partitioned_dataset",
  path: [["prefix", "orders/"]],
  columns,
  file_spec: { files: [] },
  format: "parquet",
};
const pipe = "50000000-0000-4000-8000-000000000001";
const binding = {
  ...object,
  source_id: source,
  snapshot_id: ids[2],
  source_revision: "1",
  object_index: 0,
  connector_id: "hdfs",
  format_version: 2,
  unique_keys: [],
  has_checks: false,
  columns: [{ ...columns[0], id: "f_id" }],
  file_spec: {
    files: [],
    hdfs_selection: {
      snapshot_id: ids[0],
      indices: [0, 1, 5, 6, 10, 11, 15, 16, 20, 21],
      partitions: 10,
      bytes: 1230,
    },
  },
};
const validation = {
  state: "INVALID",
  issues: [],
  schemas: { hdfs_source: binding.columns },
  runtime_checks: [],
  order: ["hdfs_source"],
};
const browser = await chromium.launch();
const results = [];
try {
  for (const theme of ["light", "dark"])
    for (const scale of [100, 125, 150]) {
      const context = await browser.newContext({
        viewport: { width: 1440, height: 900 },
        deviceScaleFactor: 2,
        serviceWorkers: "block",
      });
      context.setDefaultTimeout(4500);
      const page = await context.newPage();
      let draft;
      const bindings = [];
      const writes = [],
        errors = [],
        unexpected = [];
      page.on("pageerror", (error) => errors.push(error.name));
      await context.route("**/*", (route) => {
        const req = route.request(),
          url = new URL(req.url()),
          path = url.pathname;
        if (url.origin !== origin) return route.abort();
        if (assets.has(path))
          return route.fulfill({
            body: assets.get(path),
            contentType: path.endsWith(".css")
              ? "text/css"
              : "application/javascript",
          });
        if (!path.startsWith("/api/") && path !== "/health")
          return route.fulfill({
            body: assets.get("/index.html"),
            contentType: "text/html",
          });
        const body = req.postDataJSON();
        let json = [];
        if (path === "/health") json = { status: "ok" };
        else if (path.endsWith("/connectors")) json = [profile];
        else if (path.endsWith("/connections"))
          json = [
            {
              source_id: source,
              connector_id: "hdfs",
              name: "UAT Hadoop",
              revision: "1",
              read_enabled: true,
              configuration: { root: "demo" },
            },
          ];
        else if (path.endsWith("/snapshots"))
          json = writes.length ? snapshots : snapshots.slice(0, 2);
        else if (path.endsWith("/partitions")) {
          json = {
            ...snapshots[0],
            snapshot_id: body.snapshot_id,
            object_index: 0,
            format: "parquet",
            scope: "orders/",
            inventory_complete: true,
            stale: false,
            columns,
            previous_columns: body.compare_to ? columns : null,
            schema_status: body.compare_to ? "SAME" : null,
            partitions: Array.from({ length: 25 }, (_, i) => {
              const status = body.compare_to
                ? ["ADDED", "MODIFIED", "DELETED", "UNCHANGED", "UNKNOWN"][
                    i % 5
                  ]
                : null;
              const path =
                "year=2026/day=" +
                i +
                "/" +
                "long_file_name_".repeat(7) +
                ".parquet";
              return {
                id: String(i),
                keys: [
                  { name: "year", value: "2026" },
                  { name: "day", value: String(i) },
                ],
                status,
                selectable: status !== "DELETED",
                bytes: status === "DELETED" ? 0 : 123,
                file_count: status === "DELETED" ? 0 : 1,
                files: [
                  {
                    path,
                    status,
                    before:
                      body.compare_to && status !== "ADDED"
                        ? { ...file, size: status === "MODIFIED" ? 100 : 123 }
                        : null,
                    after: status === "DELETED" ? null : file,
                  },
                ],
              };
            }),
          };
        } else if (path.endsWith("/partition-selection")) {
          writes.push(body);
          json = { id: ids[2], object_index: 0, source_id: source };
        } else if (path.endsWith("/connector-snapshots/" + ids[2]))
          json = { ...snapshots[2], payload: { objects: [object] } };
        else if (path.endsWith("/pipelines/bindings")) {
          bindings.push(body);
          json = binding;
        } else if (path.endsWith("/pipelines") && req.method() === "POST") {
          draft = {
            ...body,
            id: pipe,
            revision: 1,
            latest_version: 0,
            validation,
          };
          json = draft;
        } else if (path.endsWith("/pipelines/" + pipe)) json = draft;
        else if (path.endsWith("/pipelines/" + pipe + "/validate"))
          json = validation;
        else if (path.endsWith("/pipelines/registry"))
          json = [
            { type: "Source", inputs: [], outputs: ["out"], defaults: {} },
          ];
        else if (
          req.method() !== "GET" ||
          path.includes("/discover") ||
          path.includes("/preview")
        )
          unexpected.push(path);
        return route.fulfill({ json });
      });
      await context.addInitScript(
        (state) =>
          location.origin === "http://127.0.0.1:49161" &&
          localStorage.setItem(
            "dfm-ui-v2",
            JSON.stringify({ state, version: 0 }),
          ),
        { theme, scale, explorer: false },
      );
      await page.goto(origin + "/connectors");
      await page.getByLabel("Активное подключение").selectOption(source);
      await page.getByRole("button", { name: "Каталог партиций" }).click();
      const panel = page.getByRole("region", { name: "Каталог партиций HDFS" });
      await panel.getByLabel("Текущий снимок").selectOption(ids[0]);
      await panel.getByRole("button", { name: "Следующая" }).click();
      await expect(panel.getByText("Страница 2 из 2")).toBeVisible();
      await panel
        .getByLabel("Сравнить с предыдущим снимком")
        .selectOption(ids[1]);
      await panel.getByLabel("Состояние партиции").selectOption("delta");
      await panel.getByRole("button", { name: 'year="2026" (10)' }).click();
      await panel
        .getByRole("button", { name: "Выбрать результаты ветви (10)" })
        .click();
      await panel
        .locator("summary")
        .filter({ hasText: "Файлы (" })
        .first()
        .click();
      await expect(panel.getByText(/mtime/).first()).toBeVisible();
      await expect(panel.getByText(/к чтению 1.230 Б/)).toBeVisible();
      const metrics = await panel.evaluate((el) => {
        const controls = [
          ...el.querySelectorAll("button,input,select,summary"),
        ].filter((e) => e.getClientRects().length);
        const overflow = controls
          .filter(
            (e) => e.tagName !== "SELECT" && e.scrollWidth > e.clientWidth + 2,
          )
          .map((e) => e.textContent);
        const overlap = [];
        for (const [i, control] of controls.entries()) {
          const a = control.getBoundingClientRect();
          for (const other of controls.slice(i + 1)) {
            const b = other.getBoundingClientRect();
            if (
              a.left < b.right - 1 &&
              b.left < a.right - 1 &&
              a.top < b.bottom - 1 &&
              b.top < a.bottom - 1
            )
              overlap.push([control.textContent, other.textContent]);
          }
        }
        return {
          theme: document.documentElement.dataset.theme,
          scale: getComputedStyle(document.documentElement).fontSize,
          dpr: devicePixelRatio,
          width: el.clientWidth,
          scrollWidth: el.scrollWidth,
          overflow,
          overlap,
        };
      });
      assert.equal(metrics.theme, theme);
      assert.equal(metrics.scale, (16 * scale) / 100 + "px");
      assert.equal(metrics.scrollWidth, metrics.width);
      assert.deepEqual(metrics.overlap, []);
      assert.deepEqual(metrics.overflow, []);
      await panel
        .getByRole("button", { name: "Сохранить выбор как снимок" })
        .click();
      await expect(panel.getByRole("link")).toHaveAttribute(
        "href",
        "/pipelines?selection=" + ids[2] + "&source=" + source,
      );
      assert.equal(writes.length, 1);
      assert.equal(writes[0].snapshot_id, ids[0]);
      assert.deepEqual(
        writes[0].partition_ids.sort(),
        ["0", "1", "5", "6", "10", "11", "15", "16", "20", "21"].sort(),
      );
      const [designer] = await Promise.all([
        context.waitForEvent("page"),
        panel.getByRole("link").click(),
      ]);
      designer.on("pageerror", (error) => errors.push(error.name));
      const dialog = designer.getByRole("dialog", { name: "Новый поток" });
      await expect(dialog.getByText(/партиций 10 · файлов 10/)).toBeVisible();
      await dialog
        .getByLabel("Название", { exact: true })
        .fill("HDFS selection");
      await dialog
        .getByRole("button", { name: "Создать", exact: true })
        .click();
      await expect(
        designer.locator('.react-flow__node[data-id="hdfs_source"]'),
      ).toBeVisible();
      assert.deepEqual(bindings, [
        { source_id: source, snapshot_id: ids[2], object_index: 0 },
      ]);
      assert.equal(draft.definition.nodes.length, 1);
      assert.equal(draft.definition.nodes[0].type, "Source");
      assert.deepEqual(draft.definition.nodes[0].config, {
        binding,
        columns: ["f_id"],
      });
      assert.deepEqual(errors, []);
      assert.deepEqual(unexpected, []);
      results.push({
        ...metrics,
        selected: writes[0].partition_ids.length,
        sourceBinding: "PASS",
      });
      console.log(theme, scale, "PASS");
      await context.close();
    }
  mkdirSync("../tests/v055", { recursive: true });
  writeFileSync(
    "../tests/v055/browser.json",
    JSON.stringify(
      {
        profile: "Browser fixture, intercepted API, synthetic HDFS inventory",
        steps: [
          "Storage Explorer",
          "pagination",
          "snapshot comparison",
          "ADDED + MODIFIED",
          "tree branch",
          "file details",
          "selection summary",
          "derived snapshot",
          "Designer link",
          "create Pipeline with exact snapshot, partition indices and Source binding",
          "render Source node",
        ],
        results,
      },
      null,
      2,
    ) + "\n",
  );
} finally {
  await browser.close();
}
