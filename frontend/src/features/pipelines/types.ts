export const nodeTypes = [
  "Source",
  "Filter",
  "Select",
  "Transform",
  "Cast",
  "Constant",
  "Join",
  "Union",
  "Aggregate",
  "Sort",
  "Distinct",
  "Mapping",
  "Target",
] as const;
export type NodeKind = (typeof nodeTypes)[number];
export interface Attribute {
  id: string;
  name: string;
  data_type: string;
  nullable: boolean;
  has_default?: boolean;
  identity?: string;
  generated?: string;
  input_id?: string;
  input_port?: string;
}
export interface Binding {
  source_id: string;
  source_revision: string;
  snapshot_id: string;
  object_index: number;
  schema?: string;
  format_version?: number;
  connector_id?: string;
  format?: string;
  dataset_id?: string;
  file_spec?: {
    lakehouse_spec?: {
      snapshot: string | null;
      schema_id: number;
      files: number;
      bytes: number;
      table_uuid: string;
      plan_hash: string;
    };
    hdfs_selection?: {
      snapshot_id: string;
      indices: number[];
      partitions: number;
      bytes: number;
    };
  };
  storage_model?: string;
  native_engine?: string;
  path?: string[][];
  name: string;
  kind: string;
  columns: Attribute[];
  unique_keys: {
    name: string;
    columns: string[];
    validated: boolean;
    deferrable: boolean;
  }[];
  has_checks: boolean;
}
export type Expr =
  | { kind: "attribute"; id: string; input?: string }
  | {
      kind: "literal";
      data_type: string;
      value: string | number | boolean | null;
    }
  | { kind: "binary"; op: string; left: Expr | null; right: Expr | null }
  | { kind: "unary"; op: string; arg: Expr | null }
  | { kind: "call"; name: string; args: (Expr | null)[] }
  | { kind: "cast"; to: string; arg: Expr | null }
  | {
      kind: "case";
      cases: { when: Expr | null; then: Expr | null }[];
      else: Expr | null;
    };
export interface GraphNode {
  id: string;
  type: NodeKind;
  label: string;
  config: Record<string, unknown>;
}
export interface GraphEdge {
  id: string;
  source: string;
  source_port: string;
  target: string;
  target_port: string;
}
export interface Definition {
  format_version: 1;
  nodes: GraphNode[];
  edges: GraphEdge[];
}
export interface Layout {
  nodes: Record<
    string,
    { x: number; y: number; width?: number; height?: number }
  >;
  viewport: { x: number; y: number; zoom: number };
  grid: boolean;
  snap_to_grid: boolean;
}
export interface Issue {
  severity: "ERROR" | "WARNING" | "INFO";
  code: string;
  message: string;
  node_id?: string;
  port?: string;
  attribute?: string;
}
export interface Validation {
  state: string;
  structural_valid: boolean;
  issues: Issue[];
  schemas: Record<string, Attribute[]>;
  runtime_checks: unknown[];
  order: string[];
}
export interface Pipeline {
  id: string;
  name: string;
  description: string;
  revision: number;
  definition: Definition;
  layout: Layout;
  validation: Validation;
  created_at: string;
  updated_at: string;
  latest_version: number | null;
}
export interface PipelineSummary {
  id: string;
  name: string;
  description: string;
  revision: number;
  state: string;
  updated_at: string;
  latest_version: number | null;
  node_count: number;
  error_count: number;
  source_ids: string[];
}
export interface RegistryNode {
  type: NodeKind;
  label: string;
  inputs: string[];
  outputs: string[];
  defaults: Record<string, unknown>;
  config_schema?: unknown;
}
export interface Version {
  id?: string;
  version: number;
  number?: number;
  name?: string;
  created_at: string;
  definition: Definition;
  layout: Layout;
  validation?: Validation;
  validation_at_save?: Validation;
  current_validation?: Validation;
  plan?: unknown;
}
export const emptyDefinition = (): Definition => ({
  format_version: 1,
  nodes: [],
  edges: [],
});
export const emptyLayout = (): Layout => ({
  nodes: {},
  viewport: { x: 0, y: 0, zoom: 1 },
  grid: true,
  snap_to_grid: true,
});
export const id = () => crypto.randomUUID();
export const fallbackRegistry: RegistryNode[] = nodeTypes.map((type) => ({
  type,
  label: type,
  inputs:
    type === "Source"
      ? []
      : ["Join", "Union"].includes(type)
        ? ["left", "right"]
        : ["in"],
  outputs: type === "Target" ? [] : ["out"],
  defaults:
    type === "Source"
      ? { binding: null, columns: [] }
      : type === "Filter"
        ? { condition: null }
        : type === "Join"
          ? { join_type: "inner", condition: null }
          : type === "Union"
            ? { mode: "all", fields: [] }
            : type === "Aggregate"
              ? { group_by: [], aggregates: [] }
              : type === "Target"
                ? {
                    binding: null,
                    mode: null,
                    conflict_keys: [],
                    update_columns: [],
                  }
                : type === "Mapping"
                  ? { binding: null, fields: [] }
                  : type === "Distinct"
                    ? {}
                    : { fields: [] },
}));
