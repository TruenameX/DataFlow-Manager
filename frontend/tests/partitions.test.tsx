import { afterEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StorageExplorer } from "../src/features/connectors/StorageExplorer";

afterEach(() => vi.unstubAllGlobals());
const source = {
  source_id: "s1",
  name: "HDFS fixture",
  revision: "r",
  connector_id: "hdfs",
  read_enabled: true,
  configuration: {},
};
const info = { size: 16, file_id: "f", mtime: 23 };
function dataset(i: number, status: string | null) {
  const keys =
    i === 0
      ? []
      : [
          { name: "region", value: i === 1 ? null : i === 2 ? "NULL" : "eu" },
          { name: "day", value: String(i).padStart(2, "0") },
        ];
  return {
    id: "p" + i,
    keys,
    status,
    bytes: 16,
    file_count: 1,
    selectable: status !== "DELETED",
    files: [
      {
        path: "test-" + i + ".parquet",
        status,
        before: status === "ADDED" ? null : info,
        after: status === "DELETED" ? null : info,
      },
    ],
  };
}
const snapshots = ["today", "base"].map((id) => ({
  id,
  collected_at: "2026-12-20T12:00:00Z",
  completeness: "visible_only",
}));
const change = (key: string, value: string) =>
  fireEvent.change(screen.getByLabelText(key), { target: { value } });
const click = (s: string) =>
  fireEvent.click(screen.getByRole("button", { name: s }));
async function mount(stale = false) {
  const saved = vi.fn();
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body || "{}"));
      calls.push({ path, body });
      if (path.endsWith("/snapshots")) return Response.json(snapshots);
      if (path.endsWith("/partitions"))
        return Response.json({
          source_id: "s1",
          snapshot_id: body.snapshot_id,
          object_index: 0,
          collected_at: snapshots[0].collected_at,
          completeness: "visible_only",
          scope: "demo/",
          format: "parquet",
          stale,
          schema_status: body.compare_to ? "CHANGED" : null,
          columns: [],
          previous_columns: null,
          partitions: Array.from({ length: 25 }, (_, i) =>
            dataset(
              i,
              body.compare_to
                ? (["ADDED", "MODIFIED", "DELETED", "UNKNOWN"][i] ??
                    "UNCHANGED")
                : null,
            ),
          ),
        });
      if (path.endsWith("/partition-selection"))
        return Response.json({
          id: "derived",
          source_id: "s1",
          object_index: 0,
        });
      throw Error("unexpected API");
    }),
  );
  render(
    <QueryClientProvider client={cache}>
      <StorageExplorer source={source} onSaved={saved} />
    </QueryClientProvider>,
  );
  click("Каталог партиций");
  await screen.findAllByText(/today/);
  change("Текущий снимок", "today");
  await screen.findByRole("table", { name: "Партиции" });
  return { saved, calls };
}
it("scopes branch selection, preserves lexical NULL, and saves only explicitly selected groups", async () => {
  const { saved, calls } = await mount();
  click('region="eu" (22)');
  click("Выбрать результаты ветви (22)");
  expect(screen.getByText(/Выбрано групп · 22/)).toBeInTheDocument();
  click("Снять выделение");
  click("Все ветви");
  change("Поиск партиций и файлов", "test-1.");
  fireEvent.click(
    screen.getByRole("checkbox", { name: 'region=NULL / day="01"' }),
  );
  change("Поиск партиций и файлов", "test-2.");
  fireEvent.click(
    screen.getByRole("checkbox", { name: 'region="NULL" / day="02"' }),
  );
  expect(screen.getByText(/вне страницы 1/)).toBeInTheDocument();
  click("Сохранить выбор как снимок");
  await waitFor(() => expect(saved).toHaveBeenCalledWith("derived"));
  const body = calls.find((c) => c.path.endsWith("/partition-selection"))!.body;
  expect(body.snapshot_id).toBe("today");
  expect((body.partition_ids as string[]).sort()).toEqual(["p1", "p2"]);
  expect(screen.getByRole("link")).toHaveAttribute(
    "href",
    "/pipelines?selection=derived&source=s1",
  );
  expect(
    calls.every(
      (c) => !c.path.includes("discover") && !c.path.includes("preview"),
    ),
  ).toBe(true);
});
it("distinguishes page and dataset, resets selection on comparison, filters added and modified only", async () => {
  const { calls } = await mount();
  click("Выбрать страницу (20)");
  expect(screen.getByText(/Выбрано групп · 20/)).toBeInTheDocument();
  click("Выбрать все результаты (25)");
  expect(screen.getByText(/Выбрано групп · 25/)).toBeInTheDocument();
  change("Сравнить с предыдущим снимком", "base");
  await screen.findByText(/изменилась/);
  expect(screen.getByText(/Выбрано групп · 0/)).toBeInTheDocument();
  change("Состояние партиции", "delta");
  click("Выбрать все результаты (2)");
  expect(screen.getByText(/файлов 2 · к чтению 32 Б/)).toBeInTheDocument();
  change("Состояние партиции", "DELETED");
  expect(screen.getByRole("checkbox")).toBeDisabled();
  change("Состояние партиции", "ADDED");
  click("Выбрать все результаты (1)");
  click("Сохранить выбор как снимок");
  await waitFor(() =>
    expect(
      calls.find((c) => c.path.endsWith("/partition-selection"))?.body
        .partition_ids,
    ).toEqual(["p0"]),
  );
});
it("rejects stale snapshot selection while keeping its catalog visible", async () => {
  await mount(true);
  expect(screen.getByRole("alert")).toHaveTextContent("устарел");
  expect(
    screen.getByRole("button", { name: "Сохранить выбор как снимок" }),
  ).toBeDisabled();
  expect(
    screen
      .getAllByRole("checkbox")
      .every((box) => box.hasAttribute("disabled")),
  ).toBe(true);
});
