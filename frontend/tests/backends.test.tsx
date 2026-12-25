import { it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BackendChoice, Backends } from "../src/features/execution/Backends";
import { useState } from "react";
import * as api from "../src/api/client";
const catalog = {
  clusters: [
    {
      cluster: "demo",
      endpoint: "https://127.0.0.1:8443",
      spark: "4.3.0",
      revision: 1,
      protocol: 1,
      gateway: "test",
    },
  ],
  operations: ["Filter", "Join"],
};
function Selector() {
  const [cluster, setCluster] = useState("");
  return (
    <BackendChoice
      cluster={cluster}
      select={setCluster}
      pipeline="p"
      version={2}
    />
  );
}
it("keeps local default and requests a preview only after explicit selection", async () => {
  const call = vi
    .spyOn(api, "request")
    .mockResolvedValueOnce(catalog)
    .mockResolvedValueOnce({
      operations: ["Source", "Filter", "Mapping"],
      sources: ["s"],
      target: "t",
      version: 2,
      fingerprint: "abc",
    });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Selector />
    </QueryClientProvider>,
  );
  const box = screen.getByRole("combobox");
  await screen.findByText(/Apache Spark · demo/);
  expect(box).toHaveValue("");
  expect(call).toHaveBeenCalledTimes(1);
  await userEvent.selectOptions(box, "demo");
  expect(await screen.findByText(/Source → Filter → Mapping/)).toBeVisible();
  expect(screen.getByText(/Строки не переданы/)).toBeVisible();
  expect(call).toHaveBeenLastCalledWith(
    "/api/v1/execution/backends/preview",
    "POST",
    { pipeline_id: "p", version: 2, cluster: "demo" },
  );
  call.mockRestore();
});
it("checks a registered profile only on click", async () => {
  const call = vi
    .spyOn(api, "request")
    .mockResolvedValueOnce(catalog)
    .mockResolvedValueOnce({ checked_at: 1234 });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Backends />
    </QueryClientProvider>,
  );
  await screen.findByText(/Filter · Join/);
  expect(call).toHaveBeenCalledTimes(1);
  await userEvent.click(screen.getByText("Проверить mTLS"));
  await screen.findByText(/Шлюз подтвердил профиль/);
  expect(call).toHaveBeenLastCalledWith(
    "/api/v1/execution/backends/check",
    "POST",
    { cluster: "demo" },
  );
  call.mockRestore();
});
import { RemoteMonitor } from "../src/features/execution/Backends";
it("preserves zero, unknown and stale job observations separately", () => {
  render(
    <RemoteMonitor
      job={{
        operation: "operation-1",
        cluster: "demo",
        state: "CANCEL_REQUESTED",
        updated: 100,
        input_rows: "0",
        output_rows: null,
      }}
    />,
  );
  expect(screen.getByText("0")).toBeVisible();
  expect(screen.getAllByText("—").length).toBeGreaterThan(1);
  expect(screen.getByText(/Сведения устарели/)).toBeVisible();
  expect(screen.queryByText(/100%/)).toBeNull();
});
