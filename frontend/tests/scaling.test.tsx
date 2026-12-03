import { beforeEach, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { App } from "../src/app/App";
import { defaults, usePreferences, useSession } from "../src/stores/workspace";
import { api } from "../src/api/client";
import { queryClient } from "../src/api/queries";
function settings() {
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createMemoryRouter([{ path: "*", element: <App /> }], {
          initialEntries: ["/settings"],
        })}
      />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  localStorage.clear();
  queryClient.clear();
  usePreferences.setState(defaults);
  useSession.setState({ tabs: [], dirty: {}, checks: {}, operations: [] });
  vi.spyOn(api, "list").mockResolvedValue([]);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response('{"status":"ok"}')),
  );
});
it("applies all scale options immediately and independently of density/theme", async () => {
  settings();
  expect(screen.getByLabelText("Масштаб интерфейса")).toHaveValue("100");
  for (const scale of [90, 100, 110, 125, 150]) {
    await userEvent.selectOptions(
      screen.getByLabelText("Масштаб интерфейса"),
      String(scale),
    );
    expect(document.documentElement.style.getPropertyValue("--ui-scale")).toBe(
      String(scale / 100),
    );
    expect(usePreferences.getState().density).toBe("standard");
  }
  await userEvent.selectOptions(
    screen.getByLabelText("Плотность"),
    "comfortable",
  );
  expect(usePreferences.getState().scale).toBe(150);
  await userEvent.selectOptions(screen.getByLabelText("Тема"), "dark");
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(usePreferences.getState().scale).toBe(150);
  await userEvent.click(screen.getByText("Установить 125%"));
  expect(usePreferences.getState().scale).toBe(125);
  expect(usePreferences.getState().density).toBe("comfortable");
});
it("hydrates legacy preferences with scale100 and retains safe settings", async () => {
  localStorage.setItem(
    "dfm-ui-v2",
    JSON.stringify({
      state: {
        theme: "dark",
        density: "compact",
        explorerWidth: 320,
        outputHeight: 240,
        expandedNav: true,
      },
      version: 0,
    }),
  );
  await usePreferences.persist.rehydrate();
  expect(usePreferences.getState()).toMatchObject({
    scale: 100,
    theme: "dark",
    density: "compact",
    explorerWidth: 320,
    outputHeight: 240,
    expandedNav: true,
  });
});
it("persists scale/density on a new hydration and resets defaults", async () => {
  settings();
  await userEvent.selectOptions(
    screen.getByLabelText("Масштаб интерфейса"),
    "150",
  );
  await userEvent.selectOptions(
    screen.getByLabelText("Плотность"),
    "comfortable",
  );
  await usePreferences.persist.rehydrate();
  expect(usePreferences.getState()).toMatchObject({
    scale: 150,
    density: "comfortable",
  });
  await userEvent.click(
    screen.getByText("Восстановить настройки по умолчанию"),
  );
  await waitFor(() =>
    expect(screen.getByLabelText("Масштаб интерфейса")).toHaveValue("100"),
  );
  expect(screen.getByLabelText("Плотность")).toHaveValue("standard");
  expect(document.documentElement.style.getPropertyValue("--ui-scale")).toBe(
    "1",
  );
});
it("rejects invalid saved scale/density without discarding legacy theme", async () => {
  localStorage.setItem(
    "dfm-ui-v2",
    JSON.stringify({
      state: { scale: 10000, density: "tiny", theme: "light" },
      version: 0,
    }),
  );
  await usePreferences.persist.rehydrate();
  expect(usePreferences.getState()).toMatchObject({
    scale: 100,
    density: "standard",
    theme: "light",
  });
});
it("shows a scalable tooltip through keyboard focus", async () => {
  settings();
  screen.getAllByRole("button", { name: "Настройки" })[0].focus();
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Настройки");
});
