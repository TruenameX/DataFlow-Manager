import { beforeEach, afterEach, expect, it, vi } from "vitest";
import {
  render,
  screen,
  fireEvent,
  waitFor,
  act,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ConnectorManager } from "../src/features/connectors/Manager";
import { BindingPicker } from "../src/features/pipelines/BindingPicker";

const connections = [
  {
    source_id: "a",
    name: "Oracle fixture",
    connector_id: "oracle",
    revision: "r1",
    configuration: {},
    read_enabled: true,
  },
  {
    source_id: "b",
    name: "MySQL fixture",
    connector_id: "mysql",
    revision: "r2",
    configuration: {},
    read_enabled: true,
  },
];
const object = {
  name: "Orders",
  kind: "table",
  path: [
    ["schema", "APP"],
    ["table", "Orders"],
  ],
  columns: [
    {
      name: "id",
      data_type: "integer",
      native_type: "NUMBER(9)",
      nullable: false,
    },
  ],
  native_metadata: {
    foreign_keys: [
      {
        name: "Orders Customer",
        columns: ["id"],
        references: { schema: "APP", table: "Customers", columns: ["id"] },
      },
    ],
    checks: [{ name: "Positive", definition: "id > 0" }],
  },
};
const saved = { id: "sa", payload: { objects: [object] } };
const history = (id: string) => [
  { id, collected_at: "2026-12-10T00:00:00Z", completeness: "visible_only" },
];
let cache: QueryClient;
let calls: {
  path: string;
  method: string;
  body: Record<string, unknown> | undefined;
}[];

beforeEach(() => {
  cache = new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity },
      mutations: { retry: false },
    },
  });
  cache.setQueryData(["connectors"], []);
  cache.setQueryData(["connections"], connections);
  cache.setQueryData(["sources"], []);
  cache.setQueryData(["connection-snapshots", "a"], history("sa"));
  cache.setQueryData(["connection-snapshots", "b"], history("sb"));
  cache.setQueryData(["connector-snapshot", "sa"], saved);
  cache.setQueryData(["connector-snapshot", "sb"], {
    id: "sb",
    payload: {
      objects: [
        {
          ...object,
          path: [
            ["database", "warehouse"],
            ["table", "Orders"],
          ],
        },
      ],
    },
  });
  calls = [];
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  cache.clear();
});
function show(element = <ConnectorManager />) {
  return render(
    <QueryClientProvider client={cache}>{element}</QueryClientProvider>,
  );
}
function response(value: unknown) {
  return new Response(JSON.stringify(value), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

it("keeps native inspector, comparison and JSON export offline", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options?: RequestInit) => {
      calls.push({
        path,
        method: options?.method ?? "GET",
        body: options?.body ? JSON.parse(String(options.body)) : undefined,
      });
      if (path === "/api/v1/connector-snapshots/compare")
        return response({ status: "compatible", unknown_properties: [] });
      throw new Error("Unexpected request");
    }),
  );
  const create = vi.fn((_blob: Blob) => "blob:synthetic-snapshot");
  const revoke = vi.fn();
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    value: create,
  });
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    value: revoke,
  });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  show();
  fireEvent.change(screen.getByLabelText("Активное подключение"), {
    target: { value: "a" },
  });
  fireEvent.change(screen.getByLabelText("Offline-снимок"), {
    target: { value: "sa" },
  });
  expect(
    await screen.findByRole("heading", { name: "APP / Orders" }),
  ).toBeVisible();
  fireEvent.click(screen.getByText("Внешние ключи и связи"));
  expect(screen.getByText("APP / Customers (id)")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Подключение для сравнения"), {
    target: { value: "b" },
  });
  fireEvent.change(screen.getByLabelText("Снимок для сравнения"), {
    target: { value: "sb" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Сравнить Dataset offline" }),
  );
  expect(
    await screen.findByLabelText("Результат offline сравнения"),
  ).toHaveTextContent("compatible");
  fireEvent.click(
    screen.getByRole("button", { name: "Экспорт сохранённого снимка JSON" }),
  );
  expect(create).toHaveBeenCalledOnce();
  expect(create.mock.calls[0][0].type).toBe("application/json");
  expect(calls).toEqual([
    {
      path: "/api/v1/connector-snapshots/compare",
      method: "POST",
      body: {
        left_snapshot: "sa",
        right_snapshot: "sb",
        left_index: 0,
        right_index: 0,
      },
    },
  ]);
});

it("selects a discovered native path without collecting until explicit submit", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options?: RequestInit) => {
      calls.push({
        path,
        method: options?.method ?? "GET",
        body: options?.body ? JSON.parse(String(options.body)) : undefined,
      });
      if (path.endsWith("/discover"))
        return response({
          items: [{ schema: "APP", name: "Orders", kind: "table" }],
          cursor: "Orders",
        });
      if (path.endsWith("/metadata")) return response({ id: "fresh" });
      if (path.endsWith("/snapshots")) return response(history("fresh"));
      if (path.endsWith("/fresh")) return response(saved);
      throw new Error("Unexpected request");
    }),
  );
  show();
  fireEvent.change(screen.getByLabelText("Активное подключение"), {
    target: { value: "a" },
  });
  fireEvent.change(screen.getByLabelText("Префикс имени Dataset"), {
    target: { value: "Ord" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Найти Dataset" }));
  fireEvent.click(await screen.findByRole("button", { name: /APP \/ Orders/ }));
  expect(
    screen.getByLabelText("Имя таблицы / object key / новый dataset prefix"),
  ).toHaveValue("Orders");
  expect(
    screen.getByLabelText("Схема (пусто — схема подключения)"),
  ).toHaveValue("APP");
  expect(calls).toEqual([
    {
      path: "/api/v1/connections/a/discover",
      method: "POST",
      body: { prefix: "Ord", limit: 50 },
    },
  ]);
  fireEvent.click(
    screen.getByRole("button", { name: "Сохранить снимок Dataset" }),
  );
  await waitFor(() =>
    expect(calls.some((call) => call.path.endsWith("/metadata"))).toBe(true),
  );
  expect(
    calls.find((call) => call.path.endsWith("/metadata"))?.body,
  ).toMatchObject({
    name: "Orders",
    schema_name: "APP",
    sample_data_read: false,
  });
});

it("does not apply an old discovery response to a different connection", async () => {
  let finish!: (value: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
    ),
  );
  show();
  fireEvent.change(screen.getByLabelText("Активное подключение"), {
    target: { value: "a" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Обнаружить Dataset" }));
  fireEvent.change(screen.getByLabelText("Активное подключение"), {
    target: { value: "b" },
  });
  await act(async () =>
    finish(response({ items: [{ schema: "APP", name: "Old Object" }] })),
  );
  expect(
    screen.queryByRole("button", { name: /Old Object/ }),
  ).not.toBeInTheDocument();
});

it("shows and searches the complete native Dataset path in the binding selector", async () => {
  cache.setQueryData(["metadata-history", "a"], history("sa"));
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => response(saved)),
  );
  show(<BindingPicker binding={null} onChange={() => {}} />);
  fireEvent.change(screen.getByLabelText("Подключение"), {
    target: { value: "a" },
  });
  fireEvent.change(screen.getByLabelText("Снимок"), {
    target: { value: "sa" },
  });
  fireEvent.change(screen.getByLabelText("Поиск объектов"), {
    target: { value: "app / orders" },
  });
  expect(
    await screen.findByRole("button", { name: /APP \/ Orders/ }),
  ).toBeVisible();
});
