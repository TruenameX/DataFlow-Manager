import { beforeEach, describe, it, expect, vi } from "vitest";
import {
  render,
  screen,
  fireEvent,
  waitFor,
  act,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import type { ReactNode } from "react";
import { PipelineDesigner } from "../src/features/pipelines/Designer";
import { pipelineApi, PipelineError } from "../src/features/pipelines/api";
import {
  fallbackRegistry,
  emptyLayout,
  type Pipeline,
  type Validation,
} from "../src/features/pipelines/types";
import { usePipelineUI } from "../src/features/pipelines/store";
import { useSession } from "../src/stores/workspace";
vi.mock("@xyflow/react", () => ({
  ReactFlowProvider: ({ children }: { children: ReactNode }) => children,
  ReactFlow: ({
    nodes,
    onNodeClick,
    children,
  }: {
    nodes: { id: string; data: { node: { label: string } } }[];
    onNodeClick: (event: object, node: { id: string }) => void;
    children: ReactNode;
  }) => (
    <div>
      {nodes.map((n) => (
        <button key={n.id} onClick={() => onNodeClick({}, n)}>
          Выбрать {n.data.node.label}
        </button>
      ))}
      {children}
    </div>
  ),
  useReactFlow: () => ({
    fitView: vi.fn(),
    screenToFlowPosition: (p: unknown) => p,
  }),
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  Handle: () => null,
  Position: { Left: "left", Right: "right" },
}));
const validation: Validation = {
  state: "INVALID",
  structural_valid: false,
  issues: [],
  schemas: {},
  runtime_checks: [],
  order: [],
};
const original: Pipeline = {
  id: "p",
  name: "Original",
  description: "",
  revision: 1,
  definition: {
    format_version: 1,
    nodes: [{ id: "node", type: "Distinct", label: "Distinct", config: {} }],
    edges: [],
  },
  layout: { ...emptyLayout(), nodes: { node: { x: 1, y: 2 } } },
  validation,
  created_at: "2026-12-03",
  updated_at: "2026-12-03",
  latest_version: null,
};
function mount() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/pipelines/p"]}>
        <Routes>
          <Route path="/pipelines/:id" element={<PipelineDesigner />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  usePipelineUI.setState({ tabs: [], buffers: {} });
  vi.spyOn(pipelineApi, "get").mockResolvedValue(structuredClone(original));
  vi.spyOn(pipelineApi, "registry").mockResolvedValue(fallbackRegistry);
  vi.spyOn(pipelineApi, "validate").mockResolvedValue(validation);
});
describe("Designer saves", () => {
  it("deletes a node and its layout before saving", async () => {
    const save = vi
      .spyOn(pipelineApi, "save")
      .mockImplementation(async (_id, body) => ({
        ...original,
        ...body,
        revision: 2,
      }));
    mount();
    await screen.findByDisplayValue("Original");
    fireEvent.click(screen.getByText("Выбрать Distinct"));
    fireEvent.click(screen.getByRole("button", { name: /^Удалить$/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Сохранить$/ }));
    await waitFor(() => expect(save).toHaveBeenCalled());
    expect(save.mock.calls[0][1].definition.nodes).toEqual([]);
    expect(save.mock.calls[0][1].layout.nodes).toEqual({});
    await waitFor(() =>
      expect(screen.getByText(/Draft · ревизия 2/)).toBeInTheDocument(),
    );
    expect(usePipelineUI.getState().buffers.p.revision).toBe(2);
    expect(useSession.getState().dirty["pipeline:p"]).toBe(false);
  });
  it("locks editing and ignores keyboard edits until delayed save completes", async () => {
    let complete!: (p: Pipeline) => void;
    const save = vi.spyOn(pipelineApi, "save").mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    mount();
    const name = await screen.findByLabelText("Название потока");
    fireEvent.change(name, { target: { value: "Saved value" } });
    fireEvent.click(screen.getByRole("button", { name: /^Сохранить$/ }));
    await waitFor(() => expect(name).toBeDisabled());
    fireEvent.change(name, { target: { value: "Must not replace" } });
    fireEvent.keyDown(window, { key: "z", ctrlKey: true });
    expect(save).toHaveBeenCalledTimes(1);
    await act(async () =>
      complete({ ...original, name: "Saved value", revision: 2 }),
    );
    await waitFor(() => expect(name).toHaveValue("Saved value"));
    expect(name).toBeEnabled();
    await waitFor(() =>
      expect(screen.getByText(/Draft · ревизия 2/)).toBeInTheDocument(),
    );
    expect(usePipelineUI.getState().buffers.p.revision).toBe(2);
  });
  it("does not reopen a workspace tab after a save response arrives after unmount", async () => {
    let complete!: (p: Pipeline) => void;
    vi.spyOn(pipelineApi, "save").mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const view = mount();
    await screen.findByDisplayValue("Original");
    fireEvent.click(screen.getByRole("button", { name: /^Сохранить$/ }));
    await waitFor(() =>
      expect(screen.getByLabelText("Название потока")).toBeDisabled(),
    );
    view.unmount();
    usePipelineUI.getState().close("p");
    await act(async () => complete({ ...original, revision: 2 }));
    expect(usePipelineUI.getState().tabs).toEqual([]);
  });
});
it("keeps the editor locked through the whole publish lifecycle", async () => {
  let complete!: () => void;
  vi.spyOn(pipelineApi, "save").mockResolvedValue({ ...original, revision: 2 });
  vi.spyOn(pipelineApi, "publish").mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = () =>
          resolve({
            version: 1,
            created_at: "2026-12-03",
            definition: original.definition,
            layout: original.layout,
          });
      }),
  );
  const view = mount();
  const input = await screen.findByLabelText("Название потока");
  fireEvent.click(screen.getByRole("button", { name: "Сохранить версию" }));
  await waitFor(() => expect(pipelineApi.publish).toHaveBeenCalled());
  expect(input).toBeDisabled();
  await act(async () => complete());
  await waitFor(() => expect(input).toBeEnabled());
  view.unmount();
});
it("reloads a conflicted draft even when the server query value is unchanged", async () => {
  vi.spyOn(pipelineApi, "save").mockRejectedValue(
    new Error("private diagnostic"),
  );
  vi.spyOn(window, "confirm").mockReturnValue(true);
  mount();
  const input = await screen.findByLabelText("Название потока");
  fireEvent.change(input, { target: { value: "Unsaved local draft" } });
  fireEvent.click(screen.getByRole("button", { name: /^Сохранить$/ }));
  await screen.findByRole("button", {
    name: "Перезагрузить сохранённый draft",
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Перезагрузить сохранённый draft" }),
  );
  await waitFor(() => expect(input).toHaveValue("Original"));
  expect(usePipelineUI.getState().buffers.p.name).toBe("Original");
  expect(useSession.getState().dirty["pipeline:p"]).toBe(false);
});

it("preserves a dirty draft when reload fails despite cached query data", async () => {
  vi.spyOn(pipelineApi, "save").mockRejectedValue(
    new PipelineError("pipeline_conflict"),
  );
  vi.spyOn(window, "confirm").mockReturnValue(true);
  mount();
  const input = await screen.findByLabelText("Название потока");
  fireEvent.change(input, { target: { value: "Unsaved offline draft" } });
  fireEvent.click(screen.getByRole("button", { name: /^Сохранить$/ }));
  await screen.findByText(/Поток изменён в другом окне/);
  vi.mocked(pipelineApi.get).mockRejectedValueOnce(
    new PipelineError("operation_unavailable"),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Перезагрузить сохранённый draft" }),
  );
  await screen.findByText("API или служебная БД временно недоступны");
  expect(input).toHaveValue("Unsaved offline draft");
  expect(input).toBeEnabled();
  expect(usePipelineUI.getState().buffers.p.name).toBe("Unsaved offline draft");
  expect(useSession.getState().dirty["pipeline:p"]).toBe(true);
  expect(screen.getByText(/Draft · ревизия 1/)).toBeInTheDocument();
});
