import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { ExpressionEditor } from "../src/features/pipelines/Expression";
import {
  canConnect,
  duplicateSelection,
  removeSelection,
  autoLayout,
} from "../src/features/pipelines/graph";
import {
  emptyLayout,
  fallbackRegistry,
  type Definition,
} from "../src/features/pipelines/types";
import { pipelineApi, PipelineError } from "../src/features/pipelines/api";
const graph: Definition = {
  format_version: 1,
  nodes: [
    { id: "a", type: "Source", label: "Source", config: {} },
    { id: "b", type: "Filter", label: "Filter", config: {} },
    { id: "c", type: "Target", label: "Target", config: {} },
  ],
  edges: [
    {
      id: "e",
      source: "a",
      source_port: "out",
      target: "b",
      target_port: "in",
    },
  ],
};
describe("Pipeline authoring", () => {
  it("rejects cycles, occupied inputs and unsupported ports while permitting branching", () => {
    expect(canConnect(graph, "b", "out", "a", "in", fallbackRegistry)).toBe(
      false,
    );
    expect(canConnect(graph, "a", "out", "b", "in", fallbackRegistry)).toBe(
      false,
    );
    expect(canConnect(graph, "b", "out", "c", "in", fallbackRegistry)).toBe(
      true,
    );
    expect(canConnect(graph, "a", "out", "c", "in", fallbackRegistry)).toBe(
      true,
    );
    expect(canConnect(graph, "c", "out", "b", "in", fallbackRegistry)).toBe(
      false,
    );
  });
  it("duplicates a selected subgraph with new identities and internal references", () => {
    const def = structuredClone(graph);
    def.nodes[1].config = { condition: { kind: "attribute", id: "a:c1" } };
    const result = duplicateSelection(def, emptyLayout(), ["a", "b"]);
    expect(result.selected).toHaveLength(2);
    const copy = result.definition.nodes.find(
      (n) => n.id === result.selected[1],
    )!;
    expect(JSON.stringify(copy.config)).toContain(result.selected[0] + ":c1");
    expect(result.definition.edges).toHaveLength(2);
    expect(result.definition.nodes[0].id).toBe("a");
  });
  it("removes incident edges with deleted nodes and lays out dependencies", () => {
    expect(removeSelection(graph, ["b"]).edges).toHaveLength(0);
    const out = autoLayout(graph, emptyLayout());
    expect(out.nodes.b.x).toBeGreaterThan(out.nodes.a.x);
    expect(graph.nodes).toHaveLength(3);
  });
  it("creates structured expressions through accessible controls", () => {
    const change = vi.fn();
    const { rerender } = render(
      <ExpressionEditor
        value={null}
        onChange={change}
        attributes={[
          { id: "s:c1", name: "amount", data_type: "numeric", nullable: false },
        ]}
      />,
    );
    fireEvent.change(screen.getByLabelText("Вид выражения"), {
      target: { value: "attribute" },
    });
    expect(change).toHaveBeenLastCalledWith({ kind: "attribute", id: "" });
    rerender(
      <ExpressionEditor
        value={{ kind: "attribute", id: "" }}
        onChange={change}
        attributes={[
          { id: "s:c1", name: "amount", data_type: "numeric", nullable: false },
        ]}
      />,
    );
    fireEvent.change(screen.getByLabelText("Атрибут выражения"), {
      target: { value: "s:c1" },
    });
    expect(change).toHaveBeenLastCalledWith({ kind: "attribute", id: "s:c1" });
  });
  it("sends one mutation and gives a safe actionable concurrent-change error", async () => {
    const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: "pipeline_conflict",
            message: "sensitive server diagnostic",
          },
        }),
        { status: 409 },
      ),
    );
    await expect(
      pipelineApi.save("id", {
        expected_revision: 1,
        name: "Draft",
        description: "",
        definition: graph,
        layout: emptyLayout(),
      }),
    ).rejects.toMatchObject({
      message: expect.stringContaining("другом окне"),
    });
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(new PipelineError("unknown").message).not.toContain("unknown");
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Inspector } from "../src/features/pipelines/Inspector";
import { MappingVisual } from "../src/features/pipelines/MappingVisual";
import { reconcileClonedAttributes } from "../src/features/pipelines/graph";
it("provides a structured inspector for each registered component", () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("[]"));
  for (const registry of fallbackRegistry) {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const view = render(
      <QueryClientProvider client={client}>
        <Inspector
          node={{
            id: "n",
            type: registry.type,
            label: registry.label,
            config: registry.defaults,
          }}
          attributes={[
            { id: "s:c1", name: "id", data_type: "integer", nullable: false },
          ]}
          output={[]}
          onChange={vi.fn()}
        />
      </QueryClientProvider>,
    );
    expect(
      screen.getByRole("heading", { name: registry.type }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Название узла")).toBeInTheDocument();
    view.unmount();
  }
});
it("allows visual manual mapping without rendering every connection", () => {
  const onMap = vi.fn();
  const onSelect = vi.fn();
  const attrs = [
    { id: "a", name: "input_id", data_type: "integer", nullable: false },
  ];
  const target = [
    { id: "c1", name: "target_id", data_type: "integer", nullable: false },
  ];
  const { rerender } = render(
    <MappingVisual
      attributes={attrs}
      targets={target}
      fields={[]}
      onSelect={onSelect}
      onMap={onMap}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /input_id/ }));
  expect(onSelect).toHaveBeenCalledWith("a");
  rerender(
    <MappingVisual
      attributes={attrs}
      targets={target}
      fields={[]}
      selected="a"
      onSelect={onSelect}
      onMap={onMap}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /target_id/ }));
  expect(onMap).toHaveBeenCalledWith("c1", "a");
  expect(
    screen.getByLabelText("Связи выбранного атрибута"),
  ).toBeInTheDocument();
});
it("reconciles cloned Join references against canonical backend schemas", () => {
  const result = reconcileClonedAttributes(
    {
      format_version: 1,
      nodes: [
        {
          id: "newTransform",
          label: "Transform",
          type: "Transform",
          config: {
            fields: [
              { expression: { kind: "attribute", id: "newJoin:left:oldhash" } },
            ],
          },
        },
      ],
      edges: [],
    },
    {
      state: "INVALID",
      structural_valid: false,
      issues: [],
      runtime_checks: [],
      order: ["source", "join"],
      schemas: {
        source: [
          {
            id: "source:c1",
            name: "id",
            data_type: "integer",
            nullable: false,
          },
        ],
        join: [
          {
            id: "join:left:oldhash",
            input_id: "source:c1",
            input_port: "left",
            name: "id",
            data_type: "integer",
            nullable: false,
          },
        ],
      },
    },
    {
      state: "INVALID",
      structural_valid: false,
      issues: [],
      runtime_checks: [],
      order: ["newSource", "newJoin"],
      schemas: {
        newJoin: [
          {
            id: "newJoin:left:newhash",
            input_id: "newSource:c1",
            input_port: "left",
            name: "id",
            data_type: "integer",
            nullable: false,
          },
        ],
      },
    },
    new Map([
      ["source", "newSource"],
      ["join", "newJoin"],
      ["transform", "newTransform"],
    ]),
  );
  expect(JSON.stringify(result)).toContain("newJoin:left:newhash");
});
it("can select the right attribute when both Join inputs share its identity", () => {
  const onChange = vi.fn();
  render(
    <ExpressionEditor
      value={{ kind: "attribute", id: "same", input: "left" }}
      onChange={onChange}
      attributes={[
        {
          id: "same",
          name: "id",
          data_type: "integer",
          nullable: false,
          input_port: "left",
        },
        {
          id: "same",
          name: "id",
          data_type: "integer",
          nullable: false,
          input_port: "right",
        },
      ]}
    />,
  );
  fireEvent.change(screen.getByLabelText("Атрибут выражения"), {
    target: { value: "right|same" },
  });
  expect(onChange).toHaveBeenCalledWith({
    kind: "attribute",
    id: "same",
    input: "right",
  });
});

import { BindingPicker } from "../src/features/pipelines/BindingPicker";
import type { Binding } from "../src/features/pipelines/types";
import { waitFor, act } from "@testing-library/react";
it("applies a delayed binding through the latest callback and ignores it after unmount", async () => {
  const binding: Binding = {
    source_id: "s",
    source_revision: "r",
    snapshot_id: "snap",
    object_index: 0,
    schema: "public",
    name: "orders",
    kind: "table",
    columns: [],
    unique_keys: [],
    has_checks: false,
  };
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(["sources"], [{ id: "s", name: "Source" }]);
  client.setQueryData(
    ["metadata-history", "s"],
    [{ id: "snap", collected_at: "2026-12-03", completeness: "complete" }],
  );
  client.setQueryData(
    ["pipeline-objects", "snap", "", 0],
    [{ id: 0, schema: "public", name: "orders", kind: "table" }],
  );
  let complete!: (b: Binding) => void;
  vi.spyOn(pipelineApi, "binding").mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  const first = vi.fn(),
    latest = vi.fn();
  const wrap = (callback: (b: Binding) => void) => (
    <QueryClientProvider client={client}>
      <BindingPicker binding={binding} onChange={callback} />
    </QueryClientProvider>
  );
  const view = render(wrap(first));
  fireEvent.change(screen.getByLabelText("Снимок"), {
    target: { value: "snap" },
  });
  fireEvent.click(await screen.findByRole("button", { name: /public.orders/ }));
  view.rerender(wrap(latest));
  await act(async () => complete(binding));
  expect(first).not.toHaveBeenCalled();
  expect(latest).toHaveBeenCalledWith(binding);
  fireEvent.click(screen.getByRole("button", { name: /public.orders/ }));
  await waitFor(() => expect(pipelineApi.binding).toHaveBeenCalledTimes(2));
  view.unmount();
  await act(async () => complete(binding));
  expect(latest).toHaveBeenCalledTimes(1);
});
