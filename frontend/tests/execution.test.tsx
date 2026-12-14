import { beforeEach, it, expect, vi } from "vitest";
import { render, screen, waitFor, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  MemoryRouter,
  Routes,
  Route,
  createMemoryRouter,
  RouterProvider,
} from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  ExecutionDetail,
  ExecutionCatalog,
} from "../src/features/execution/Workspace";
import {
  executionApi,
  executionRequest,
  ExecutionError,
  type Run,
  type Plan,
} from "../src/features/execution/api";
import { api } from "../src/api/client";
import { useExecutionUI } from "../src/features/execution/store";
import { useSession } from "../src/stores/workspace";
import { PrepareRun } from "../src/features/execution/Prepare";
import { pipelineApi } from "../src/features/pipelines/api";
import { emptyLayout, type Version } from "../src/features/pipelines/types";
const id = "11111111-1111-4111-8111-111111111111";
const binding = {
  source_id: "source",
  source_revision: "2026-12-03T00:00:00.000000Z",
  snapshot_id: "snapshot",
  object_index: 0,
  schema: "etl",
  name: "result",
  kind: "table",
  columns: [],
  unique_keys: [],
  has_checks: false,
};
const run: Run = {
  id,
  pipeline_id: "pipeline",
  pipeline_version_id: "version",
  pipeline_name: "Synthetic ETL",
  version_number: 1,
  state: "READY",
  error_code: null,
  cleanup_confirmed: true,
  specification_digest: "a".repeat(64),
  metrics: {},
  readiness: { ready: true },
  created_at: "2026-12-03T00:00:00Z",
  started_at: null,
  finished_at: null,
  updated_at: "2026-12-03T00:00:00Z",
};
const plan: Plan = {
  format_version: 1,
  runtime: "bounded profile",
  strategy: "postgres",
  stages: [],
  targets: [
    {
      node_id: "target",
      mapping_node: "mapping",
      binding,
      mode: "append",
      conflict_keys: [],
      update_columns: [],
    },
  ],
  limits: { batch_rows: 10000 },
  checks: [],
  snapshot_scope: "per source",
  commit_scope: "per target",
};
function mount(detail = true) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter
        initialEntries={[detail ? "/execution/" + id : "/execution"]}
      >
        <Routes>
          <Route path="/execution/:id" element={<ExecutionDetail />} />
          <Route path="/execution" element={<ExecutionCatalog />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  useExecutionUI.setState({ tabs: [] });
  useSession.setState({ operations: [] });
  vi.spyOn(api, "list").mockResolvedValue([]);
  vi.spyOn(executionApi, "get").mockResolvedValue(run);
  vi.spyOn(executionApi, "plan").mockResolvedValue(plan);
  vi.spyOn(executionApi, "nodes").mockResolvedValue([]);
  vi.spyOn(executionApi, "targets").mockResolvedValue([]);
});
it("opening run and cancelling confirmation never initiates execution", async () => {
  const launch = vi.spyOn(executionApi, "launch");
  const cancel = vi.spyOn(executionApi, "cancel");
  mount();
  await screen.findByRole("heading", { name: "Synthetic ETL" });
  await userEvent.click(screen.getByRole("button", { name: "Запустить ETL…" }));
  expect(
    screen.getByRole("dialog", { name: "Подтвердить фактическую загрузку" }),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Вернуться" }));
  expect(launch).not.toHaveBeenCalled();
  expect(cancel).not.toHaveBeenCalled();
});
it("explicit start reuses request identity after uncertain HTTP failure and never retries automatically", async () => {
  const launch = vi
    .spyOn(executionApi, "launch")
    .mockRejectedValueOnce(new ExecutionError("network_error"))
    .mockResolvedValue({ ...run, state: "QUEUED" });
  mount();
  await screen.findByRole("heading", { name: "Synthetic ETL" });
  await userEvent.click(screen.getByRole("button", { name: "Запустить ETL…" }));
  await userEvent.click(
    screen.getByRole("button", { name: "Подтверждаю: запустить ETL" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("API недоступен");
  expect(launch).toHaveBeenCalledTimes(1);
  await userEvent.click(
    screen.getByRole("button", { name: "Подтверждаю: запустить ETL" }),
  );
  await waitFor(() => expect(launch).toHaveBeenCalledTimes(2));
  expect(launch.mock.calls[0][1]).toBe(launch.mock.calls[1][1]);
  expect(launch.mock.calls[1][2]).toEqual(["target"]);
});
it("disabled execution profile shows setup guidance without loading run history", async () => {
  vi.spyOn(executionApi, "capabilities").mockResolvedValue({
    enabled: false,
    admission_blocked: true,
  });
  const list = vi.spyOn(executionApi, "list");
  mount(false);
  expect(await screen.findByText("Execution profile выключен")).toBeVisible();
  expect(list).not.toHaveBeenCalled();
});
it("untrusted server diagnostics and parameter strings never become error text", async () => {
  const fetch = vi.fn().mockResolvedValue(
    new Response(
      JSON.stringify({
        error: { code: "unknown", message: "sensitive fixture string" },
      }),
      { status: 500 },
    ),
  );
  vi.stubGlobal("fetch", fetch);
  try {
    await executionRequest("/runs");
    throw new Error("expected failure");
  } catch (error) {
    expect(error).toBeInstanceOf(ExecutionError);
    expect((error as Error).message).not.toContain("sensitive");
  }
  expect(fetch).toHaveBeenCalledTimes(1);
});

function preparation(mode = "upsert", target = binding) {
  vi.mocked(api.list).mockResolvedValue([
    {
      id: "source",
      name: "Synthetic target",
      host: "127.0.0.1",
      port: 6543,
      database: "fixture",
      username: "writer",
      created_at: binding.source_revision,
      updated_at: binding.source_revision,
    },
  ]);
  const version: Version = {
    id: "version",
    version: 1,
    number: 1,
    created_at: binding.source_revision,
    layout: emptyLayout(),
    definition: {
      format_version: 1,
      nodes: [
        {
          id: "target",
          type: "Target",
          label: "Target",
          config: { binding: target, mode },
        },
      ],
      edges: [],
    },
  };
  vi.spyOn(pipelineApi, "versions").mockResolvedValue([version]);
  vi.spyOn(pipelineApi, "version").mockResolvedValue(version);
  const permission = {
    id: "permission",
    source_id: binding.source_id,
    source_revision: binding.source_revision,
    schema: binding.schema,
    name: binding.name,
    modes: ["append"],
  };
  const permissions = vi
    .spyOn(executionApi, "permissions")
    .mockResolvedValue([permission]);
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const router = createMemoryRouter(
    [
      { path: "/pipelines/:id", element: <PrepareRun pipelineId="pipeline" /> },
      { path: "/execution/:id", element: <h1>Unexpected navigation</h1> },
      { path: "/elsewhere", element: <h1>Other work</h1> },
    ],
    { initialEntries: ["/pipelines/pipeline"] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, permission, permissions };
}
it("grant confirmation explicitly preserves the previously permitted load mode", async () => {
  const { permission, permissions } = preparation();
  const grant = vi.spyOn(executionApi, "grant").mockImplementation(async () => {
    permissions.mockResolvedValue([
      { ...permission, modes: ["append", "upsert"] },
    ]);
    return { ...permission, modes: ["append", "upsert"] };
  });
  const prepare = vi.spyOn(executionApi, "prepare");
  await userEvent.click(
    screen.getByRole("button", { name: "Подготовить запуск" }),
  );
  const grantButton = await screen.findByRole("button", {
    name: "Разрешить назначение…",
  });
  await waitFor(() => expect(grantButton).toBeEnabled());
  await userEvent.click(grantButton);
  expect(screen.getByText("APPEND, UPSERT", { exact: true })).toBeVisible();
  await userEvent.click(
    screen.getByRole("button", { name: "Разрешить запись в эту таблицу" }),
  );
  await waitFor(() =>
    expect(grant).toHaveBeenCalledWith(binding, ["append", "upsert"]),
  );
  expect(
    await screen.findByText("Запись разрешена", { exact: true }),
  ).toBeVisible();
  expect(prepare).not.toHaveBeenCalled();
});
it("late preparation reply does not navigate away from subsequent work", async () => {
  const { router } = preparation("append");
  let release!: (value: Run) => void;
  const prepare = vi.spyOn(executionApi, "prepare").mockReturnValue(
    new Promise((resolve) => {
      release = resolve;
    }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Подготовить запуск" }),
  );
  const prepareButton = await screen.findByRole("button", {
    name: "Проверить готовность",
  });
  await waitFor(() => expect(prepareButton).toBeEnabled());
  await userEvent.click(prepareButton);
  await waitFor(() => expect(prepare).toHaveBeenCalledTimes(1));
  await act(async () => {
    await router.navigate("/elsewhere");
  });
  await act(async () => {
    release({ ...run, state: "PREPARING" });
    await Promise.resolve();
  });
  expect(screen.getByRole("heading", { name: "Other work" })).toBeVisible();
  expect(router.state.location.pathname).toBe("/elsewhere");
});
it.each([
  "oracle",
  "clickhouse",
  "greenplum",
  "vertica",
  "starrocks",
  "teradata",
  "outdated",
])(
  "uses the matching v2 connection for %s grant admission",
  async (connector) => {
    const connector_id = connector === "outdated" ? "oracle" : connector;
    const target = {
      ...binding,
      format_version: 2,
      connector_id,
      source_id: "generic",
      dataset_id: "dataset",
    };
    const fetch = vi.fn(async () =>
      Response.json([
        {
          source_id: target.source_id,
          connector_id,
          name: "Data warehouse",
          revision:
            connector === "outdated" ? "changed" : target.source_revision,
          configuration: {},
        },
      ]),
    );
    vi.stubGlobal("fetch", fetch);
    try {
      const { permission } = preparation("append", target);
      const grant = vi
        .spyOn(executionApi, "grant")
        .mockResolvedValue(permission);
      await userEvent.click(
        screen.getByRole("button", { name: "Подготовить запуск" }),
      );
      if (connector === "teradata") {
        expect(
          await screen.findByText("Teradata недоступна для ETL."),
        ).toBeVisible();
        expect(screen.queryByText("Разрешить назначение…")).toBeNull();
        expect(screen.getByText("Проверить готовность")).toBeDisabled();
        return;
      }
      await screen.findByText(/Data warehouse/);
      const authorize = screen.getByText("Разрешить назначение…");
      if (connector === "outdated") {
        expect(screen.getByText(/Ревизия изменилась/)).toBeVisible();
        expect(authorize).toBeDisabled();
      } else {
        await waitFor(() => expect(authorize).toBeEnabled());
        await userEvent.click(authorize);
        expect(grant).not.toHaveBeenCalled();
        await userEvent.click(
          screen.getByText("Разрешить запись в эту таблицу"),
        );
        expect(grant).toHaveBeenCalledWith(target, ["append"]);
      }
    } finally {
      vi.unstubAllGlobals();
    }
  },
);
