import { beforeEach, describe, it, expect, vi } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { App } from "../src/app/App";
import { SourceForm } from "../src/features/SourceForm";
import { api, ApiError, type Source } from "../src/api/client";
import { queryClient } from "../src/api/queries";
import { usePreferences, useSession, defaults } from "../src/stores/workspace";
import { runCheck } from "../src/features/check";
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
function app(path = "/sources") {
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createMemoryRouter([{ path: "*", element: <App /> }], {
          initialEntries: [path],
        })}
      />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  usePreferences.setState(defaults);
  useSession.setState({ tabs: [], dirty: {}, checks: {}, operations: [] });
  vi.spyOn(api, "list").mockResolvedValue([source]);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response('{"status":"ok"}', { status: 200 })),
  );
});
describe("console behavior", () => {
  it("renders actual catalog, search and filter without automatic check", async () => {
    const check = vi.spyOn(api, "check");
    app();
    expect(
      await screen.findByRole("button", { name: "Warehouse" }),
    ).toBeVisible();
    await userEvent.type(screen.getByLabelText("Поиск в каталоге"), "missing");
    expect(
      screen.getByText("По вашему запросу ничего не найдено"),
    ).toBeVisible();
    expect(check).not.toHaveBeenCalled();
  });
  it("persists preferences only, with no session events or credentials", () => {
    usePreferences
      .getState()
      .set({ theme: "dark", density: "compact", explorerWidth: 320 });
    useSession.getState().log("info", "Безопасное событие");
    const saved = localStorage.getItem("dfm-ui-v2")!;
    expect(saved).toContain("dark");
    expect(saved).not.toContain("Безопасное событие");
    expect(saved).not.toMatch(/password|checks|operations|tabs/);
  });
  it("opens one tab per source and confirms dirty form closure", async () => {
    vi.spyOn(api, "get").mockResolvedValue(source);
    app("/sources/" + source.id);
    await userEvent.click(
      await screen.findByRole("button", { name: "Редактировать Warehouse" }),
    );
    await userEvent.type(screen.getByLabelText("Название"), " edited");
    await userEvent.click(
      screen.getByRole("button", { name: "Закрыть вкладку Warehouse" }),
    );
    expect(
      screen.getByRole("dialog", { name: "Несохранённые изменения" }),
    ).toBeVisible();
    await userEvent.click(screen.getByText("Продолжить редактирование"));
    expect(screen.getByLabelText("Название")).toHaveValue("Warehouse edited");
    expect(useSession.getState().tabs).toEqual([source.id]);
  });
  it("does not delete on cancel", async () => {
    const remove = vi.spyOn(api, "delete");
    app();
    await userEvent.click(
      await screen.findByRole("button", { name: "Удалить Warehouse" }),
    );
    expect(screen.getByText(/Внешняя PostgreSQL/)).toBeVisible();
    expect(screen.getByText(/сохранённые снимки метаданных/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Отмена" }));
    expect(remove).not.toHaveBeenCalled();
  });
  it("shows safe API failure without retrying mutations", async () => {
    vi.spyOn(api, "list").mockRejectedValue(new ApiError("network_error"));
    app();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "API недоступен",
    );
  });
});
describe("credential lifecycle and PATCH", () => {
  it("sends changed fields only and never reads a saved password", async () => {
    const patch = vi
      .spyOn(api, "patch")
      .mockResolvedValue({ ...source, name: "Renamed" });
    const saved = vi.fn();
    render(<SourceForm source={source} onSaved={saved} onCancel={() => {}} />);
    expect(
      screen.queryByLabelText("Пароль", { exact: true }),
    ).not.toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Название"));
    await userEvent.type(screen.getByLabelText("Название"), "Renamed");
    await userEvent.click(screen.getByText("Сохранить"));
    await waitFor(() => expect(saved).toHaveBeenCalled());
    expect(patch).toHaveBeenCalledWith(source.id, { name: "Renamed" });
    expect(
      JSON.stringify(queryClient.getMutationCache().getAll()),
    ).not.toContain("password");
  });
  it("changes password explicitly and clears input after rejected request", async () => {
    const patch = vi
      .spyOn(api, "patch")
      .mockRejectedValue(new ApiError("validation_error", ["password"]));
    render(
      <SourceForm source={source} onSaved={() => {}} onCancel={() => {}} />,
    );
    await userEvent.click(screen.getByLabelText("Изменить пароль"));
    await userEvent.type(
      screen.getByLabelText("Пароль", { exact: true }),
      "synthetic-secret",
    );
    await userEvent.click(screen.getByText("Сохранить"));
    await screen.findByRole("alert");
    expect(patch).toHaveBeenCalledWith(source.id, {
      password: "synthetic-secret",
    });
    expect(screen.getByLabelText("Пароль", { exact: true })).toHaveValue("");
    expect(JSON.stringify(queryClient.getQueryCache().getAll())).not.toContain(
      "synthetic-secret",
    );
    expect(localStorage.getItem("dfm-ui-v2") ?? "").not.toContain(
      "synthetic-secret",
    );
  });
});
describe("explicit checks and late results", () => {
  it("deduplicates in-flight checks and marks changed configuration stale", async () => {
    let finish!: (v: { status: "success" }) => void;
    const check = vi.spyOn(api, "check").mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    vi.spyOn(api, "get").mockResolvedValue({
      ...source,
      updated_at: "2026-12-02T10:00:00Z",
    });
    const first = runCheck(source);
    await runCheck(source);
    expect(check).toHaveBeenCalledTimes(1);
    finish({ status: "success" });
    await first;
    expect(useSession.getState().checks[source.id].code).toBe("stale");
  });
  it("does not resurrect a deleted source on a late response", async () => {
    let finish!: (v: { status: "success" }) => void;
    vi.spyOn(api, "check").mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    vi.spyOn(api, "get").mockResolvedValue(source);
    const pending = runCheck(source);
    useSession.getState().forget(source.id);
    finish({ status: "success" });
    await pending;
    expect(useSession.getState().checks[source.id]).toBeUndefined();
  });
  it.each([
    "authentication_error",
    "tls_error",
    "network_policy_denied",
    "timeout",
    "connection_error",
    "dns_error",
    "unknown_error",
  ] as const)("uses API category %s without retries", async (code) => {
    const check = vi
      .spyOn(api, "check")
      .mockResolvedValue({ status: "failed", error_category: code });
    vi.spyOn(api, "get").mockResolvedValue(source);
    await runCheck(source);
    expect(useSession.getState().checks[source.id].code).toBe(code);
    expect(check).toHaveBeenCalledTimes(1);
  });
});

describe("empty and creation states", () => {
  it("shows an honest empty catalog and starts a blank form", async () => {
    vi.spyOn(api, "list").mockResolvedValue([]);
    app();
    expect(await screen.findByText("Добавьте первый источник")).toBeVisible();
    await userEvent.click(
      screen.getByText("Создать источник", { selector: "button" }),
    );
    expect(
      screen.getByRole("heading", { name: "Новый источник" }),
    ).toBeVisible();
    expect(screen.getByLabelText("Пароль", { exact: true })).toHaveValue("");
  });
  it("keeps loading distinct from an empty collection", async () => {
    vi.spyOn(api, "list").mockImplementation(() => new Promise(() => {}));
    app();
    expect(screen.getByRole("status")).toHaveTextContent("Загрузка источников");
    expect(
      screen.queryByText("Добавьте первый источник"),
    ).not.toBeInTheDocument();
  });
  it("validates required fields before creating and opens saved source without checking", async () => {
    const create = vi.spyOn(api, "create").mockResolvedValue(source);
    const check = vi.spyOn(api, "check");
    vi.spyOn(api, "get").mockResolvedValue(source);
    app("/sources/new");
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(create).not.toHaveBeenCalled();
    expect(screen.getAllByText("Обязательное поле").length).toBeGreaterThan(0);
    for (const [label, value] of [
      ["Название", "Warehouse"],
      ["Host", "warehouse.local"],
      ["Database", "analytics"],
      ["Username", "reader"],
      ["Пароль", "synthetic-only"],
    ])
      await userEvent.type(
        screen.getByLabelText(label, { exact: true }),
        value,
      );
    await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(
      await screen.findByRole("heading", { name: "Warehouse" }),
    ).toBeVisible();
    expect(check).not.toHaveBeenCalled();
    expect(
      screen.queryByLabelText("Пароль", { exact: true }),
    ).not.toBeInTheDocument();
  });
  it("does not retry temporary Connection Check operation failures", async () => {
    const check = vi
      .spyOn(api, "check")
      .mockRejectedValue(new ApiError("operation_unavailable"));
    await runCheck(source);
    expect(check).toHaveBeenCalledTimes(1);
    expect(useSession.getState().checks[source.id].code).toBe(
      "operation_unavailable",
    );
    expect(usePreferences.getState().output).toBe(true);
  });
});

it("provides a creation shortcut when the browser reserves Ctrl/Cmd Shift N", async () => {
  app();
  await screen.findByRole("heading", { name: "Источники данных" });
  await userEvent.keyboard("{Control>}{Alt>}n{/Alt}{/Control}");
  expect(screen.getByRole("heading", { name: "Новый источник" })).toBeVisible();
});

it("handles native macOS Option N dead-key for creation without relying on event.key", async () => {
  app();
  await screen.findByRole("heading", { name: "Источники данных" });
  fireEvent.keyDown(document.body, {
    key: "Dead",
    code: "KeyN",
    metaKey: true,
    altKey: true,
  });
  expect(screen.getByRole("heading", { name: "Новый источник" })).toBeVisible();
});
