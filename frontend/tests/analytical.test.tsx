import { afterEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  AnalyticalMetadata,
  ConnectorManager,
} from "../src/features/connectors/Manager";
import { Inspector } from "../src/features/pipelines/Inspector";
import { LoadPublications } from "../src/features/execution/Workspace";
import type { Binding, GraphNode } from "../src/features/pipelines/types";
import type { Outcome } from "../src/features/execution/api";

vi.mock("../src/features/pipelines/BindingPicker", () => ({
  BindingPicker: () => <div>Saved binding</div>,
}));
afterEach(() => vi.unstubAllGlobals());

it("disables a native-unverified profile even when its driver is installed", () => {
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  cache.setQueryData(
    ["connectors"],
    [
      {
        connector_id: "teradata",
        name: "Teradata",
        category: "analytical",
        status: "not_verified",
        driver_available: true,
        supported_versions: [],
        authentication_methods: ["password"],
        configuration_schema: { properties: {} },
        authentication_schema: { properties: {} },
        capabilities: {},
        limitations: ["No real server evidence"],
      },
    ],
  );
  cache.setQueryData(["connections"], [{ source_id: "saved", connector_id: "teradata", name: "Archived" }]);
  cache.setQueryData(["sources"], []);
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={cache}>
      <ConnectorManager />
    </QueryClientProvider>,
  );
  expect(screen.getByText(/NOT VERIFIED/)).toBeVisible();
  fireEvent.click(
    screen.getByRole("button", { name: "Создать подключение Teradata" }),
  );
  expect(
    screen.getByRole("button", { name: "Создать подключение Teradata" }),
  ).toBeDisabled();
  expect(
    screen.queryByLabelText("Название подключения"),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("option", { name: /Archived/ })).toBeDisabled();
  expect(fetch).not.toHaveBeenCalled();
  cache.clear();
});

it("shows applicable analytical metadata while omitting empty or irrelevant sections", () => {
  render(
    <AnalyticalMetadata
      value={{
        distribution: { policytype: "p", keys: ["tenant"] },
        engine: "ao_column",
        compression: { algorithm: "zstd" },
        partitions: [],
        projections: {},
        table_model: null,
      }}
    />,
  );
  expect(screen.getByLabelText("Distribution")).toHaveTextContent("tenant");
  expect(screen.getByLabelText("Storage")).toHaveTextContent("ao_column");
  expect(screen.queryByLabelText("Projections")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Partitions")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Table Model")).not.toBeInTheDocument();
});

function binding(connector: string, model?: string, engine?: string): Binding {
  return {
    source_id: "synthetic",
    source_revision: "r1",
    snapshot_id: "saved",
    object_index: 0,
    connector_id: connector,
    storage_model: model,
    native_engine: engine,
    name: "orders",
    kind: "table",
    columns: [
      { id: "key", name: "key", data_type: "integer", nullable: false },
    ],
    unique_keys: [
      { name: "key", columns: ["key"], validated: true, deferrable: false },
    ],
    has_checks: false,
  };
}
function showTarget(b: Binding, change = vi.fn()) {
  const node: GraphNode = {
    id: "target",
    label: "Target",
    type: "Target",
    config: { binding: b, mode: null, conflict_keys: [], update_columns: [] },
  };
  return {
    ...render(
      <Inspector node={node} attributes={[]} output={[]} onChange={change} />,
    ),
    change,
  };
}

it.each([
  ["DUP_KEYS", true, false],
  ["PRIMARY_KEYS", false, true],
  ["AGG_KEYS", false, false],
  ["UNIQUE_KEYS", false, false],
])(
  "enforces StarRocks %s write choices from saved model facts",
  (model, append, upsert) => {
    showTarget(binding("starrocks", model));
    const modes = screen.getByLabelText("Режим загрузки");
    expect(
      Boolean(within(modes).queryByRole("option", { name: "Append" })),
    ).toBe(append);
    expect(
      Boolean(within(modes).queryByRole("option", { name: "Upsert" })),
    ).toBe(upsert);
    expect(screen.getByLabelText("Механизм загрузки")).toHaveValue(
      "stream_load",
    );
  },
);

it.each([
  ["heap", true],
  ["ao_row", false],
  ["ao_column", false],
])(
  "limits Greenplum %s Upsert and preserves explicit mode selection",
  (engine, upsert) => {
    const { change } = showTarget(binding("greenplum", undefined, engine));
    expect(
      Boolean(
        within(screen.getByLabelText("Режим загрузки")).queryByRole("option", {
          name: "Upsert",
        }),
      ),
    ).toBe(upsert);
    expect(screen.getByLabelText("Механизм загрузки")).toHaveValue("copy");
    fireEvent.change(screen.getByLabelText("Режим загрузки"), {
      target: { value: "append" },
    });
    expect(change.mock.calls[0][0].config).toMatchObject({
      mode: "append",
      load_method: null,
    });
  },
);

it("does not add analytical fields to historical PostgreSQL target edits", () => {
  const { change } = showTarget(binding("postgresql"));
  expect(screen.queryByLabelText("Механизм загрузки")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Режим загрузки"), {
    target: { value: "append" },
  });
  expect(change.mock.calls[0][0].config).not.toHaveProperty("load_method");
});

it("shows per-load native counters and unknown publication without inventing progress", () => {
  const target: Outcome = {
    node_id: "target",
    state: "IN_DOUBT",
    rows_transferred: 12,
    rows_committed: null,
    verification: "unknown",
    backend_pid: null,
    error_code: "publication_unknown",
    effects: {
      strategy: "asynchronous_load",
      acknowledged_rows: null,
      created_objects: [],
      published_objects: [],
      partial: false,
      unknown: true,
      cleanup_confirmed: null,
      loads: [
        {
          label: "synthetic-label",
          operation_id: "load-7",
          submitted_rows: 12,
          accepted_rows: 11,
          rejected_rows: 1,
          load_status: "PUBLISH_TIMEOUT",
          publication_status: "UNKNOWN",
        },
        {
          label: "synthetic-unknown",
          operation_id: null,
          submitted_rows: 3,
          accepted_rows: null,
          rejected_rows: null,
          load_status: "IN_DOUBT",
          publication_status: "UNKNOWN",
        },
      ],
    },
  };
  const { container } = render(<LoadPublications targets={[target]} />);
  expect(screen.getByText(/synthetic-label/)).toBeVisible();
  const rows = screen.getAllByRole("row");
  expect(rows[1]).toHaveTextContent("11");
  expect(rows[1]).toHaveTextContent("PUBLISH_TIMEOUT");
  expect(within(rows[2]).getAllByText("неизвестно")).toHaveLength(2);
  expect(container).not.toHaveTextContent("100%");
  expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
});

it("renders unknown view nullability from an offline snapshot without a connection", () => {
  const cache = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  cache.setQueryData(["connectors"], []);
  cache.setQueryData(
    ["connections"],
    [
      {
        source_id: "v",
        name: "Vertica saved",
        connector_id: "vertica",
        revision: "r1",
        configuration: {},
        read_enabled: true,
      },
    ],
  );
  cache.setQueryData(["sources"], []);
  cache.setQueryData(
    ["connection-snapshots", "v"],
    [
      {
        id: "snapshot",
        collected_at: "2026-12-11T00:00:00Z",
        completeness: "visible_only",
      },
    ],
  );
  cache.setQueryData(["connector-snapshot", "snapshot"], {
    id: "snapshot",
    payload: {
      objects: [
        {
          name: "view_orders",
          kind: "view",
          path: [
            ["schema", "public"],
            ["view", "view_orders"],
          ],
          columns: [
            {
              name: "amount",
              data_type: "decimal",
              native_type: "NUMERIC(38,12)",
              nullable: true,
              nullability_known: false,
            },
          ],
        },
      ],
    },
  });
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  render(
    <QueryClientProvider client={cache}>
      <ConnectorManager />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText("Активное подключение"), {
    target: { value: "v" },
  });
  fireEvent.change(screen.getByLabelText("Offline-снимок"), {
    target: { value: "snapshot" },
  });
  expect(screen.getByText("NUMERIC(38,12)")).toBeVisible();
  expect(screen.getByRole("cell", { name: "неизвестно" })).toBeVisible();
  expect(fetch).not.toHaveBeenCalled();
  cache.clear();
});

it.each(["numeric(38,0)", "text"])(
  "does not offer StarRocks Upsert for unsupported key type %s",
  (data_type) => {
    const saved = binding("starrocks", "PRIMARY_KEYS");
    saved.columns[0].data_type = data_type;
    showTarget(saved);
    expect(
      within(screen.getByLabelText("Режим загрузки")).queryByRole("option", {
        name: "Upsert",
      }),
    ).not.toBeInTheDocument();
  },
);

it("shows native Vertica partition expressions and physical column encodings", () => {
  render(
    <AnalyticalMetadata
      value={{
        partition_expression: "year(stamp)",
        storage_model: "columnar",
        projection_columns: [
          {
            projection_name: "orders_p",
            encoding_type: "RLE",
            sort_position: 1,
          },
        ],
      }}
    />,
  );
  expect(screen.getByLabelText("Partitions")).toHaveTextContent("year(stamp)");
  expect(screen.getByLabelText("Storage")).toHaveTextContent("columnar");
  expect(screen.getByLabelText("Projections")).toHaveTextContent("RLE");
});

it("keeps an imported Teradata target unavailable even with a validated key", () => {
  showTarget(binding("teradata"));
  expect(screen.getByRole("alert")).toHaveTextContent("Teradata");
  expect(screen.queryByLabelText("Режим загрузки")).toBeNull();
});
