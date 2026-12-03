import {Catalog} from '../src/features/Sources';
// Independent review regressions for R1–R3; fixtures contain synthetic values only.
import { beforeEach, it, expect, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  createMemoryRouter,
  RouterProvider,
  useNavigate,
} from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { App } from "../src/app/App";
import { SourceForm } from "../src/features/SourceForm";
import { api, type Source } from "../src/api/client";
import { queryClient } from "../src/api/queries";
import { usePreferences, useSession, defaults } from "../src/stores/workspace";
const a: Source = {
  id: "27e9ee4b-adb4-4fd0-b76b-b84676957036",
  name: "Review A",
  host: "a.local",
  port: 5432,
  database: "analytics",
  username: "reader",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};
const b: Source = {
  ...a,
  id: "e3b53580-65fd-49ef-8852-245ed7e10f6b",
  name: "Review B",
  host: "b.local",
};
beforeEach(() => {
  queryClient.clear();
  localStorage.clear();
  usePreferences.setState(defaults);
  useSession.setState({ tabs: [], dirty: {}, checks: {}, operations: [] });
  vi.spyOn(api, "list").mockResolvedValue([a, b]);
  vi.spyOn(api, "get").mockResolvedValue(a);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response('{"status":"ok"}', { status: 200 })),
  );
});
function BackButton() {
  const go = useNavigate();
  return <button onClick={() => go(-1)}>Browser back</button>;
}
it("REVIEW R1 fixed: router POP confirms and can preserve a dirty form", async () => {
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createMemoryRouter(
          [
            {
              path: "*",
              element: (
                <>
                  <BackButton />
                  <App />
                </>
              ),
            },
          ],
          { initialEntries: ["/sources", "/sources/" + a.id], initialIndex: 1 },
        )}
      />
    </QueryClientProvider>,
  );
  await userEvent.click(
    await screen.findByRole("button", { name: "Редактировать Review A" }),
  );
  await userEvent.type(screen.getByLabelText("Название"), " unsaved");
  expect(useSession.getState().dirty[a.id]).toBe(true);
  await userEvent.click(screen.getByText("Browser back"));
  await userEvent.click(screen.getByText("Browser back"));
  expect(
    screen.getByRole("dialog", { name: "Несохранённые изменения" }),
  ).toBeVisible();
  await userEvent.click(screen.getByText("Продолжить редактирование"));
  expect(screen.getByLabelText("Название")).toHaveValue("Review A unsaved");
  expect(useSession.getState().dirty[a.id]).toBe(true);
});
it("REVIEW R2 fixed: refreshed source prop does not add untouched fields to PATCH", async () => {
  const patch = vi
    .spyOn(api, "patch")
    .mockResolvedValue({ ...a, name: "Changed" });
  const props = { onSaved: vi.fn(), onCancel: vi.fn() };
  const view = render(<SourceForm source={a} {...props} />);
  await userEvent.clear(screen.getByLabelText("Название"));
  await userEvent.type(screen.getByLabelText("Название"), "Changed");
  view.rerender(
    <SourceForm
      source={{
        ...a,
        host: "concurrent-new.local",
        updated_at: "2026-12-02T10:00:00Z",
      }}
      {...props}
    />,
  );
  await userEvent.click(screen.getByText("Сохранить"));
  await waitFor(() => expect(patch).toHaveBeenCalled());
  expect(patch).toHaveBeenCalledWith(a.id, { name: "Changed" });
});
it("REVIEW R3 fixed: deleting B preserves the dirty form of A", async () => {
  vi.spyOn(api, "delete").mockResolvedValue();
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createMemoryRouter([{ path: "*", element: <App /> }], {
          initialEntries: ["/sources/" + a.id],
        })}
      />
    </QueryClientProvider>,
  );
  await userEvent.click(
    await screen.findByRole("button", { name: "Редактировать Review A" }),
  );
  await userEvent.type(screen.getByLabelText("Название"), " unsaved");
  await userEvent.click(screen.getByLabelText("Меню Review B"));
  const menu = screen.getByLabelText("Меню Review B").parentElement!;
  await userEvent.click(
    [...menu.querySelectorAll("button")].find(
      (v) => v.textContent === "Удалить",
    )!,
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Удалить конфигурацию" }),
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("dialog", { name: "Удалить конфигурацию?" }),
    ).not.toBeInTheDocument(),
  );
  expect(screen.getByLabelText("Название")).toHaveValue("Review A unsaved");
  expect(useSession.getState().dirty[a.id]).toBe(true);
});
it("REVIEW R4 fixed: late create response preserves the current workspace", async () => {
  let finish!: (s: Source) => void;
  vi.spyOn(api, "create").mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const router = createMemoryRouter([{ path: "*", element: <App /> }], {
    initialEntries: ["/sources/new"],
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  for (const [field, value] of [
    ["Название", "Created"],
    ["Host", "a.local"],
    ["Database", "analytics"],
    ["Username", "reader"],
    ["Пароль", "synthetic-only"],
  ])
    await userEvent.type(screen.getByLabelText(field), value);
  await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
  await userEvent.click(screen.getByRole("button", { name: "Обзор" }));
  await userEvent.click(
    screen.getByRole("button", { name: "Отбросить изменения" }),
  );
  expect(router.state.location.pathname).toBe("/");
  finish({ ...a, name: "Created" });
  await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2));
  expect(router.state.location.pathname).toBe("/");
});
it("REVIEW R4 follow-up fixed: a late create preserves the dirty flag of a newer form", async () => {
  let finish!: (s: Source) => void;
  vi.spyOn(api, "create").mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const router = createMemoryRouter([{ path: "*", element: <App /> }], {
    initialEntries: ["/sources/new"],
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  for (const [field, value] of [
    ["Название", "Created"],
    ["Host", "a.local"],
    ["Database", "analytics"],
    ["Username", "reader"],
    ["Пароль", "synthetic-only"],
  ])
    await userEvent.type(screen.getByLabelText(field), value);
  await userEvent.click(screen.getByRole("button", { name: "Сохранить" }));
  await userEvent.click(screen.getByRole("button", { name: "Обзор" }));
  await userEvent.click(
    screen.getByRole("button", { name: "Отбросить изменения" }),
  );
  await userEvent.click(
    screen.getByRole("button", { name: /Добавить источник/ }),
  );
  await userEvent.type(screen.getByLabelText("Название"), "Newer unsaved form");
  expect(useSession.getState().dirty.new).toBe(true);
  finish({ ...a, name: "Created" });
  await waitFor(() => expect(api.list).toHaveBeenCalledTimes(2));
  expect(screen.getByLabelText("Название")).toHaveValue("Newer unsaved form");
  expect(useSession.getState().dirty.new).toBe(true);
});

it('REVIEW AC6: filters differentiated check states and sorts name/port rows',async()=>{
 const c={...a,id:'e3b53580-65fd-49ef-8852-245ed7e10f6c',name:'Review C',port:6432};
 const lowPort={...b,port:1111};
 vi.mocked(api.list).mockResolvedValue([lowPort,c,a]);
 useSession.getState().check(a.id,{code:'success',version:a.updated_at,at:1});
 useSession.getState().check(b.id,{code:'timeout',version:b.updated_at,at:1});
 render(<QueryClientProvider client={queryClient}><Catalog open={()=>{}} create={()=>{}} edit={()=>{}} remove={()=>{}}/></QueryClientProvider>);
 await screen.findByRole('button',{name:'Review A'});
 const rowNames=()=>Array.from(document.querySelectorAll('tbody tr')).map(row=>row.querySelector('td button')?.textContent);
 expect(rowNames()).toEqual(['Review A','Review B','Review C']);
 await userEvent.selectOptions(screen.getByLabelText('Фильтр проверок'),'success');expect(rowNames()).toEqual(['Review A']);
 await userEvent.selectOptions(screen.getByLabelText('Фильтр проверок'),'errors');expect(rowNames()).toEqual(['Review B']);
 await userEvent.selectOptions(screen.getByLabelText('Фильтр проверок'),'unchecked');expect(rowNames()).toEqual(['Review C']);
 await userEvent.selectOptions(screen.getByLabelText('Фильтр проверок'),'all');
 await userEvent.click(screen.getByRole('button',{name:'Название'}));expect(rowNames()).toEqual(['Review C','Review B','Review A']);
 await userEvent.click(screen.getByRole('button',{name:'Port'}));expect(rowNames()).toEqual(['Review B','Review A','Review C']);
 await userEvent.click(screen.getByRole('button',{name:'Port'}));expect(rowNames()).toEqual(['Review C','Review A','Review B']);
});
