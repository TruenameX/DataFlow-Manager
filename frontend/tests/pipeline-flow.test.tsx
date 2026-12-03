import { it, vi, expect } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import { PipelineDesigner } from "../src/features/pipelines/Designer";
import { pipelineApi } from "../src/features/pipelines/api";
import {
  fallbackRegistry,
  emptyLayout,
  type Pipeline,
  type Validation,
} from "../src/features/pipelines/types";
import { usePipelineUI } from "../src/features/pipelines/store";
it("mounts the real ReactFlow editor for an empty draft without a selection update loop", async () => {
  class Observer {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", Observer);
  const validation: Validation = {
    state: "INVALID",
    structural_valid: false,
    issues: [],
    schemas: {},
    runtime_checks: [],
    order: [],
  };
  const value: Pipeline = {
    id: "empty",
    name: "Empty actual canvas",
    description: "",
    revision: 1,
    definition: { format_version: 1, nodes: [], edges: [] },
    layout: emptyLayout(),
    validation,
    created_at: "2026-12-03",
    updated_at: "2026-12-03",
    latest_version: null,
  };
  vi.spyOn(pipelineApi, "get").mockResolvedValue(value);
  vi.spyOn(pipelineApi, "registry").mockResolvedValue(fallbackRegistry);
  const validate = vi
    .spyOn(pipelineApi, "validate")
    .mockResolvedValue(validation);
  usePipelineUI.setState({ tabs: [], buffers: {} });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/pipelines/empty"]}>
        <Routes>
          <Route path="/pipelines/:id" element={<PipelineDesigner />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(
    await screen.findByDisplayValue("Empty actual canvas"),
  ).toBeInTheDocument();
  expect(view.container.querySelector(".react-flow")).toBeInTheDocument();
  await waitFor(() => expect(validate).toHaveBeenCalledTimes(1), {
    timeout: 1500,
  });
  expect(screen.getByLabelText("Название потока")).toHaveValue(
    "Empty actual canvas",
  );
  view.unmount();
  vi.unstubAllGlobals();
});
