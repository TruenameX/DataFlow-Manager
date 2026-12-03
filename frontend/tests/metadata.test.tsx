import { beforeEach, it, expect, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { App } from "../src/app/App";
import { queryClient } from "../src/api/queries";
import { api, ApiError, type Source } from "../src/api/client";
import { metadataApi, type Snapshot } from "../src/features/metadata/api";
import { useMetadata } from "../src/features/metadata/store";
import { usePreferences, useSession, defaults } from "../src/stores/workspace";
const source: Source = {
  id: "27e9ee4b-adb4-4fd0-b76b-b84676957036",
  name: "Warehouse",
  host: "warehouse.local",
  port: 5432,
  database: "analytics",
  username: "reader",
  created_at: "2026-12-01T10:00:00.000000Z",
  updated_at: "2026-12-01T10:00:00.000000Z",
};
const snapshot: Snapshot = {
  id: "b3695020-669c-46c0-9c41-21ae054d6697",
  source_id: source.id,
  source_revision: source.updated_at,
  collected_at: source.updated_at,
  server_version: 140017,
  format_version: 1,
  scope: ["public"],
  completeness: "visible_only",
  stale: false,
};
function app() {
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createMemoryRouter([{ path: "*", element: <App /> }], {
          initialEntries: ["/metadata"],
        })}
      />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  useMetadata.setState({
    source: "",
    snapshot: "",
    active: "",
    tabs: [],
    jobs: {},
    handled: {},
  });
  useSession.setState({ tabs: [], dirty: {}, checks: {}, operations: [] });
  usePreferences.setState(defaults);
  vi.spyOn(api, "list").mockResolvedValue([source]);
  vi.spyOn(metadataApi, "history").mockResolvedValue([snapshot]);
  vi.spyOn(metadataApi, "objects").mockResolvedValue([
    { id: 0, schema: "public", name: "Orders", kind: "table" },
  ]);
  vi.spyOn(metadataApi, "object").mockResolvedValue({
    schema: "public",
    name: "Orders",
    kind: "table",
    comment: "<script>unsafe()</script>",
    columns: [
      { ordinal: 1, name: "id", data_type: "integer", nullable: false },
    ],
    constraints: [],
  });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response('{"status":"ok"}', { status: 200 })),
  );
});
it("browses saved snapshot without connecting and opens one object tab", async () => {
  const otherSnapshot = {
    ...snapshot,
    id: "6558cf1b-556f-49c0-bad0-c5746c269550",
    scope: ["other"],
  };
  vi.mocked(metadataApi.history).mockResolvedValue([snapshot, otherSnapshot]);
  vi.mocked(metadataApi.objects).mockImplementation(async (id) =>
    id === otherSnapshot.id
      ? [{ id: 0, schema: "other", name: "Other", kind: "table" }]
      : [{ id: 0, schema: "public", name: "Orders", kind: "table" }],
  );
  const discover = vi.spyOn(metadataApi, "discover");
  const collect = vi.spyOn(metadataApi, "collect");
  app();
  await screen.findByRole("option", { name: "Warehouse · analytics" });
  await userEvent.selectOptions(
    await screen.findByLabelText("Источник метаданных"),
    source.id,
  );
  expect(
    await screen.findByText("Сохранённый снимок", { selector: ".badge" }),
  ).toBeVisible();
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: /^Схема/ }),
    "public",
  );
  await userEvent.selectOptions(
    screen.getByLabelText("Снимок метаданных"),
    otherSnapshot.id,
  );
  await waitFor(() =>
    expect(screen.getByRole("combobox", { name: /^Схема/ })).toHaveValue(""),
  );
  expect(await screen.findByRole("button", { name: "Other" })).toBeVisible();
  await userEvent.selectOptions(
    screen.getByLabelText("Снимок метаданных"),
    snapshot.id,
  );

  await userEvent.click(await screen.findByRole("button", { name: "Orders" }));
  expect(await screen.findByRole("heading", { name: "Orders" })).toBeVisible();
  expect(
    screen.getAllByRole("button", { name: "Закрыть объект Orders" }),
  ).toHaveLength(1);
  expect(discover).not.toHaveBeenCalled();
  expect(collect).not.toHaveBeenCalled();
  const tabs = within(document.querySelector(".workspace-tabs") as HTMLElement);
  await userEvent.click(tabs.getByRole("button", { name: "Метаданные" }));
  expect(
    screen.queryByRole("heading", { name: "Orders" }),
  ).not.toBeInTheDocument();
  expect(
    await within(
      document.querySelector(".metadata-page") as HTMLElement,
    ).findByRole("button", { name: "Orders" }),
  ).toBeVisible();
  await userEvent.click(tabs.getByRole("button", { name: "Orders" }));
  expect(await screen.findByRole("heading", { name: "Orders" })).toBeVisible();
  expect(screen.getByText("<script>unsafe()</script>")).toBeVisible();
  expect(document.querySelector("script")).toBeNull();
  await userEvent.click(screen.getByRole("tab", { name: "Columns" }));
  expect(screen.getByRole("cell", { name: "integer" })).toBeVisible();
});
it("asks for confirmation before deleting a stored snapshot and honours cancel", async () => {
  const remove = vi.spyOn(metadataApi, "delete").mockResolvedValue();
  useMetadata.getState().selectSource(source.id);
  app();
  await userEvent.click(
    await screen.findByRole("button", { name: "Удалить снимок" }),
  );
  expect(
    screen.getByRole("dialog", { name: "Удалить снимок метаданных?" }),
  ).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Отмена" }));
  expect(remove).not.toHaveBeenCalled();
});
it("requires explicit schema selection and does not retry failed collection", async () => {
  const discover = vi.spyOn(metadataApi, "discover").mockResolvedValue({
    id: "job",
    source_id: source.id,
    status: "running",
    operation: "schemas",
  });
  const collect = vi.spyOn(metadataApi, "collect").mockResolvedValue({
    id: "collect",
    source_id: source.id,
    status: "running",
    operation: "collect",
  });
  vi.spyOn(metadataApi, "job").mockImplementation(async (id) =>
    id === "job"
      ? {
          id,
          source_id: source.id,
          status: "succeeded",
          operation: "schemas",
          result: {
            ...snapshot,
            schemas: [
              { name: "public", accessible: true },
              { name: "private", accessible: false },
            ],
          },
        }
      : {
          id,
          source_id: source.id,
          status: "failed",
          operation: "collect",
          error: "timeout",
        },
  );
  useMetadata.getState().selectSource(source.id);
  app();
  await userEvent.click(
    await screen.findByRole("button", { name: "Загрузить / обновить" }),
  );
  expect(
    await screen.findByRole("dialog", { name: "Область сбора метаданных" }),
  ).toBeVisible();
  expect(screen.getByLabelText("privateНет USAGE")).toBeDisabled();
  expect(collect).not.toHaveBeenCalled();
  await userEvent.click(
    screen.getByRole("button", { name: "Собрать выбранные схемы" }),
  );
  await waitFor(() => expect(collect).toHaveBeenCalledTimes(1));
  expect(collect).toHaveBeenCalledWith(source.id, ["public"]);
  expect(discover).toHaveBeenCalledTimes(1);
  await waitFor(() =>
    expect(screen.getByText(/Предыдущий снимок сохранён/)).toBeVisible(),
  );
});
it("metadata tabs and sensitive definitions never enter persisted preferences", () => {
  useMetadata.getState().open({
    source: source.id,
    snapshot: snapshot.id,
    index: 0,
    name: "Sensitive comment",
  });
  usePreferences.getState().set({ scale: 125, density: "comfortable" });
  expect(localStorage.getItem("dfm-ui-v2")).not.toMatch(
    /Sensitive|snapshot|source_id|password/,
  );
});

it("recovers after the API forgets a running session-local job", async () => {
  useMetadata.getState().selectSource(source.id);
  useMetadata.getState().setJob(source.id, "lost-job");
  const running = {
    id: "lost-job",
    source_id: source.id,
    status: "running" as const,
    operation: "collect",
  };
  queryClient.setQueryData(["metadata", "job", "lost-job"], running);
  const get = vi.spyOn(metadataApi, "job").mockResolvedValue(running);
  app();
  expect(
    await screen.findByRole("button", { name: "Загрузить / обновить" }),
  ).toBeDisabled();
  get.mockRejectedValue(new ApiError("job_not_found"));
  await queryClient.invalidateQueries({
    queryKey: ["metadata", "job", "lost-job"],
  });
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Загрузить / обновить" }),
    ).toBeEnabled(),
  );
  expect(useMetadata.getState().jobs[source.id]).toBe("");
  expect(
    screen.getByText("Операция не найдена в текущем запуске"),
  ).toBeVisible();
});
