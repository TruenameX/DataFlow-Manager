import { afterEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StorageExplorer } from "../src/features/connectors/StorageExplorer";
import { SelectionSummary } from "../src/features/pipelines/BindingPicker";
import type { Binding } from "../src/features/pipelines/types";
afterEach(() => vi.unstubAllGlobals());
const old = "9223372036854775806",
  head = "9223372036854775807";
const source = {
  source_id: "s1",
  name: "Local",
  revision: "r",
  connector_id: "local_fs",
  read_enabled: true,
  configuration: {},
};
const click = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }));
const fields = [{ id: 1, name: "oldName", type: "long", required: true }];
const pin = {
  snapshot: old,
  table_uuid: "uuid",
  files: 1,
  bytes: 15,
  schema_id: 0,
  plan_hash: "p",
};
async function mount(driver = true) {
  const calls: Record<string, string>[] = [];
  const saved = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_path: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body || "{}"));
      if (!body.action)
        return Response.json({
          driver,
          tables: Array.from({ length: 6 }, (_, i) => ({
            id: "r" + i,
            table_uuid: "uuid",
            name: "t" + i,
            namespace: "demo",
            registered: 1,
            refreshed: 2,
            current: head,
            metadata: "m.json",
          })),
        });
      calls.push(body);
      if (body.action === "save") return Response.json({ id: "selection" });
      const id = body.utc ? old : body.snapshot || head;
      return Response.json({
        pin: { ...pin, snapshot: id },
        location: "demo/t0",
        schemas: [
          {
            id: 0,
            fields: id === old ? fields : [{ ...fields[0], name: "newName" }],
          },
        ],
        current: head,
        snapshots: [head, old].map((id) => ({
          id,
          time: 1,
          schema_id: 0,
          sequence: id,
        })),
        declared_rows: "1",
        manifests: [],
        active: [
          { path: "kept.parquet", identity: "stable" },
          {
            path: id === old ? "before.parquet" : "after.parquet",
            identity: id,
          },
        ],
        specs: [],
        rows: [{ oldName: "17" }],
      });
    }),
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StorageExplorer source={source} onSaved={saved} />
    </QueryClientProvider>,
  );
  click("Lakehouse");
  await screen.findByText("demo.t0");
  return { calls, saved };
}
it("paginates registrations and filters the catalog", async () => {
  await mount();
  click("Далее");
  expect(screen.getByText("demo.t5")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Поиск таблиц"), {
    target: { value: "t2" },
  });
  expect(screen.getByText("demo.t2")).toBeVisible();
});
it("pins the exact historical ID for Preview and Pipeline after UTC selection", async () => {
  const { calls, saved } = await mount();
  click("demo.t0");
  await screen.findByText(old);
  fireEvent.change(screen.getByLabelText("Момент UTC"), {
    target: { value: "2026-01-02T03:04" },
  });
  click("Перейти по UTC");
  await screen.findByRole("heading", { name: "demo.t0 · снимок " + old });
  click("Preview");
  await screen.findByText("17");
  click("Сохранить снимок для Pipeline");
  await waitFor(() => expect(saved).toHaveBeenCalledWith("selection"));
  expect(calls[1].utc).toBe("2026-01-02T03:04:00Z");
  for (const body of calls.slice(2))
    expect(body).toMatchObject({
      snapshot: old,
      registration: "r0",
      plan_hash: "p",
    });
});
it("disables reading without the optional extra", async () => {
  await mount(false);
  expect(screen.getByText("demo.t0")).toBeDisabled();
});
it("keeps all 64-bit digits in the binding", () => {
  render(
    <SelectionSummary
      binding={{ name: "sales", file_spec: { lakehouse_spec: pin } } as Binding}
    />,
  );
  expect(screen.getByText(new RegExp(old))).toBeVisible();
});

it("compares the prior manifest and Field IDs without switching the active snapshot", async () => {
  const { calls } = await mount();
  click("demo.t0");
  await screen.findByText(old);
  const compare = screen
    .getAllByRole("button", { name: "Сравнить с выбранным" })
    .find((b) => !b.hasAttribute("disabled"));
  fireEvent.click(compare!);
  expect(await screen.findByText(/ADDED · after.parquet/)).toBeVisible();
  expect(screen.getByText(/DELETED · before.parquet/)).toBeVisible();
  expect(screen.getByText(/UNCHANGED · kept.parquet/)).toBeVisible();
  expect(screen.getByText(/oldName.*→.*newName/)).toBeVisible();
  expect(calls[1].snapshot).toBe(old);
  expect(
    screen.getByRole("heading", { name: "demo.t0 · снимок " + head }),
  ).toBeVisible();
});
