import { BindingPicker } from "../src/features/pipelines/BindingPicker";
import { afterEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StorageExplorer } from "../src/features/connectors/StorageExplorer";
import { ConnectorManager } from "../src/features/connectors/Manager";
import { Inspector } from "../src/features/pipelines/Inspector";

const local = {
  source_id: "local",
  connector_id: "local_fs",
  revision: "1",
  name: "Test root",
  configuration: { root: "sandbox" },
  read_enabled: true,
};
const catalog = {
  connector_id: "local_fs",
  name: "Local FS",
  category: "files",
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
function setup() {
  const cache = new QueryClient({
    defaultOptions: { queries: { staleTime: Infinity, retry: false } },
  });
  cache.setQueryData(["connections"], [local]);
  cache.setQueryData(["connectors"], [catalog]);
  cache.setQueryData(["sources"], []);
  cache.setQueryData(["connection-snapshots", "local"], []);
  cache.setQueryData(["metadata-history", "local"], []);
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      const body = init.body ? JSON.parse(String(init.body)) : {};
      calls.push({ path, body });
      return Response.json(
        path.endsWith("/discover")
          ? {
              items: body.prefix
                ? [{ path: "year=2026/b.csv", size: 17 }]
                : [
                    { path: "year=2026", directory: true },
                    { path: "a.csv", size: 12 },
                    { path: "book.xlsx", size: 20 },
                  ],
            }
          : path.endsWith("/preview")
            ? { rows: [{ id: "synthetic-canary" }] }
            : path.endsWith("/sheets")
              ? { sheets: ["Inventory", "Prices"] }
              : path.endsWith("/metadata")
                ? { id: "snap" }
                : path.endsWith("/connections")
                  ? init.method === "POST"
                    ? local
                    : [local]
                  : [],
      );
    }),
  );
  return { cache, calls };
}
afterEach(() => vi.unstubAllGlobals());
const click = (text: string) => fireEvent.click(screen.getByText(text));
const change = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
it("creates Local FS with the registered alias and without credentials", async () => {
  const { cache, calls } = setup();
  render(
    <QueryClientProvider client={cache}>
      <ConnectorManager />
    </QueryClientProvider>,
  );
  click("Создать подключение Local FS");
  change("Название", "Test root");
  change("Зарегистрированный корень (псевдоним)", "sandbox");
  click("Сохранить подключение");
  await screen.findByLabelText("Storage Explorer");
  expect(calls[0].body).toMatchObject({
    configuration: { root: "sandbox" },
    credentials: {},
    authentication_method: "none",
  });
});
it("chooses across folders without reading, keeps preview ephemeral and saves only the selection", async () => {
  const { cache, calls } = setup();
  const saved = vi.fn();
  render(
    <QueryClientProvider client={cache}>
      <StorageExplorer source={local} onSaved={saved} />
    </QueryClientProvider>,
  );
  expect(calls).toHaveLength(0);
  click("Открыть каталог");
  fireEvent.click(await screen.findByLabelText("a.csv"));
  click("year=2026");
  fireEvent.click(await screen.findByLabelText("year=2026/b.csv"));
  expect(calls.map((c) => c.path.split("/").at(-1))).toEqual([
    "discover",
    "discover",
  ]);
  click("Preview Data");
  await screen.findByText(/synthetic-canary/);
  expect(JSON.stringify(cache.getQueriesData({}))).not.toContain(
    "synthetic-canary",
  );
  expect(JSON.stringify(localStorage)).not.toContain("synthetic-canary");
  change("Разделитель", ";");
  expect(screen.queryByText(/synthetic-canary/)).toBeNull();
  click("Создать снимок Dataset");
  await waitFor(() => expect(saved).toHaveBeenCalledWith("snap"));
  expect(calls.at(-1)?.body).toMatchObject({
    files: ["a.csv", "year=2026/b.csv"],
    options: { delimiter: ";" },
    sample_data_read: true,
  });
  expect(JSON.stringify(calls)).not.toContain("synthetic-canary");
});
it("only reads workbook sheets on request and keeps the range with the explicit schema", async () => {
  const { cache, calls } = setup();
  render(
    <QueryClientProvider client={cache}>
      <StorageExplorer source={local} onSaved={() => {}} />
    </QueryClientProvider>,
  );
  click("Открыть каталог");
  fireEvent.click(await screen.findByLabelText("book.xlsx"));
  expect(calls).toHaveLength(1);
  click("Прочитать список листов");
  await screen.findByText("Prices");
  change("Лист Excel", "Prices");
  change("Строка заголовков", "2");
  change("Последний столбец", "1");
  change("Схема полей (JSON)", '[{"name":"id","data_type":"text"}]');
  click("Создать снимок Dataset");
  await screen.findByText("Снимок Dataset сохранён");
  expect(calls.at(-1)?.body).toMatchObject({
    format: "xlsx",
    options: { sheet: "Prices", header_row: 2, max_column: 1 },
    sample_data_read: false,
  });
});
it("saves target schema and partitions without making storage writes", async () => {
  const { cache, calls } = setup();
  render(
    <QueryClientProvider client={cache}>
      <StorageExplorer source={local} target onSaved={() => {}} />
    </QueryClientProvider>,
  );
  change("Формат Dataset", "parquet");
  change("Сжатие", "zstd");
  change("Новый каталог или prefix", "exports/");
  change("Ключи партиций через запятую", "year, month");
  change(
    "Схема полей (JSON)",
    '[{"name":"year","data_type":"integer"},{"name":"month","data_type":"integer"}]',
  );
  click("Сохранить назначение");
  await screen.findByText("Снимок Dataset сохранён");
  expect(calls).toHaveLength(1);
  expect(calls[0].path).toMatch(/metadata$/);
  expect(calls[0].body).toMatchObject({
    name: "exports/",
    format: "parquet",
    options: { compression: "zstd" },
    partition_columns: ["year", "month"],
  });
  expect(calls[0].body).not.toHaveProperty("files");
});
it.each(["local_fs", "sftp", "hdfs", "s3"])(
  "restricts %s target to create",
  async (connector_id) => {
    const { cache } = setup();
    const binding = {
      ...local,
      connector_id,
      snapshot_id: "snapshot",
      kind: "files",
      columns: [],
      unique_keys: [],
      format: "orc",
    };
    render(
      <QueryClientProvider client={cache}>
        <Inspector
          node={{
            id: "t",
            type: "Target",
            label: "Files",
            config: { binding },
          }}
          attributes={[]}
          output={[]}
          onChange={() => {}}
        />
      </QueryClientProvider>,
    );
    expect(
      screen.getByRole("option", { name: "Создать новые объекты" }),
    ).toBeVisible();
    expect(screen.queryByRole("option", { name: /Append|Upsert/ })).toBeNull();
  },
);
it.each(["development", "not_verified"])(
  "keeps %s remote connections offline only",
  (status) => {
    const { cache, calls } = setup();
    cache.setQueryData(
      ["connectors"],
      [
        {
          ...catalog,
          connector_id: "hdfs",
          name: "HDFS",
          status,
        },
      ],
    );
    cache.setQueryData(["connections"], [{ ...local, connector_id: "hdfs" }]);
    render(
      <QueryClientProvider client={cache}>
        <ConnectorManager />
      </QueryClientProvider>,
    );
    expect(screen.getByText("Создать подключение HDFS")).toBeDisabled();
    change("Активное подключение", "local");
    expect(screen.getByText("Проверить подключение")).toBeDisabled();
    expect(screen.queryByLabelText("Storage Explorer")).toBeNull();
    expect(screen.getByLabelText("Offline-снимок")).toBeVisible();
    expect(calls).toHaveLength(0);
  },
);
it("honors available_formats for both listing and parser selection", async () => {
  const { cache } = setup();
  cache.setQueryData(
    ["connectors"],
    [{ ...catalog, available_formats: ["csv"] }],
  );
  render(
    <QueryClientProvider client={cache}>
      <ConnectorManager />
    </QueryClientProvider>,
  );
  change("Активное подключение", "local");
  click("Открыть каталог");
  expect(await screen.findByLabelText("book.xlsx")).toBeDisabled();
  fireEvent.click(screen.getByLabelText("a.csv"));
  expect(
    screen.getByLabelText("Формат Dataset").querySelectorAll("option"),
  ).toHaveLength(1);
  expect(screen.getByLabelText("Формат Dataset")).toHaveValue("csv");
});
it("offers only legacy S3 manifest prefixes for files sources", async () => {
  const { cache } = setup();
  cache.setQueryData(["connectors"], [{ ...catalog, connector_id: "s3" }]);
  cache.setQueryData(["connections"], [{ ...local, connector_id: "s3" }]);
  cache.setQueryData(
    ["metadata-history", "local"],
    [{ id: "snap", collected_at: "2026-12-11", completeness: "full" }],
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      Response.json({
        payload: {
          objects: [
            {
              name: "write",
              kind: "files",
              path: [["prefix", "write/"]],
              file_spec: {},
            },
            { name: "plain", kind: "files", path: [["prefix", "plain/"]] },
            {
              name: "input",
              kind: "files",
              path: [
                ["prefix", "input/"],
                ["manifest", "legacy.json"],
              ],
            },
          ],
        },
      }),
    ),
  );
  render(
    <QueryClientProvider client={cache}>
      <BindingPicker binding={null} onChange={() => {}} />
    </QueryClientProvider>,
  );
  change("Подключение", "local");
  change("Снимок", "snap");
  expect(
    await screen.findByRole("button", { name: /legacy.json/ }),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: /write\/|plain\// })).toBeNull();
});
