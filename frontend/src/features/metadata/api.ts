import { request } from "../../api/client";
export interface Snapshot {
  id: string;
  source_id: string;
  source_revision: string;
  collected_at: string;
  server_version: number;
  scope: string[];
  completeness: string;
  stale: boolean;
  format_version: number;
}
export interface ObjectRow {
  id: number;
  schema: string;
  name: string;
  kind: string;
}
export interface Column {
  ordinal: number;
  name: string;
  data_type: string;
  nullable: boolean;
  default?: string;
  comment?: string;
  identity?: string;
  generated?: string;
}
export interface Constraint {
  name: string;
  type: string;
  column_names: string[];
  referenced_column_names?: string[];
  referenced_schema?: string;
  referenced_table?: string;
  definition: string;
  validated: boolean;
  deferrable: boolean;
}
export interface CatalogObject {
  schema: string;
  name: string;
  kind: string;
  comment?: string;
  definition?: string;
  columns?: Column[];
  constraints?: Constraint[];
  indexes?: {
    name: string;
    unique: boolean;
    primary: boolean;
    valid: boolean;
    definition: string;
  }[];
  sequence?: Record<string, unknown>[];
  category?: string;
  base_type?: string;
  enum_labels?: string[];
}
export interface Job {
  id: string;
  source_id: string;
  status: "running" | "succeeded" | "failed" | "cancelled";
  operation: string;
  error?: string;
  result?: Snapshot & { schemas?: { name: string; accessible: boolean }[] };
}
export const metadataApi = {
  history: (source: string) =>
    request<Snapshot[]>(`/api/v1/sources/${source}/metadata/snapshots`),
  objects: (snapshot: string, query: Record<string, string | number> = {}) =>
    request<ObjectRow[]>(
      `/api/v1/metadata/snapshots/${snapshot}/objects?${new URLSearchParams(Object.entries(query).map(([k, v]) => [k, String(v)]))}`,
    ),
  object: (snapshot: string, index: number) =>
    request<CatalogObject>(
      `/api/v1/metadata/snapshots/${snapshot}/objects/${index}`,
    ),
  discover: (source: string) =>
    request<Job>(`/api/v1/sources/${source}/metadata/schemas`, "POST"),
  collect: (source: string, schemas: string[]) =>
    request<Job>(`/api/v1/sources/${source}/metadata/collections`, "POST", {
      schemas,
    }),
  job: (id: string) => request<Job>(`/api/v1/metadata/jobs/${id}`),
  cancel: (id: string) => request<Job>(`/api/v1/metadata/jobs/${id}`, "DELETE"),
  delete: (id: string) =>
    request<void>(`/api/v1/metadata/snapshots/${id}`, "DELETE"),
  ddl: (snapshot: string, index: number) =>
    request<{ text: string; provenance: string }>(
      `/api/v1/metadata/snapshots/${snapshot}/objects/${index}/ddl`,
    ),
  compare: (body: unknown) =>
    request<{
      mode: string;
      items: {
        schema?: string;
        name?: string;
        kind?: string;
        status: string;
        changed_fields: string[];
        reason?: string;
      }[];
      total: number;
      counts?: Record<string, number>;
    }>("/api/v1/metadata/compare", "POST", body),
};
export const kinds: Record<string, string> = {
  table: "Таблицы",
  partitioned_table: "Секционированные таблицы",
  view: "Представления",
  materialized_view: "Материализованные представления",
  sequence: "Последовательности",
  type: "Типы",
};
export const collectionErrors: Record<string, string> = {
  network_policy_denied: "Запрещено сетевой политикой",
  dns_error: "Не удалось разрешить адрес",
  timeout: "Истекло ограничение времени",
  tls_error: "Ошибка TLS",
  authentication_error: "Ошибка аутентификации",
  connection_error: "Источник недоступен",
  unknown_error: "Источник отклонил подключение",
  scope_unavailable: "Схема отсутствует или недоступна",
  unsupported_version: "Версия PostgreSQL не проверена; поддерживаются 14 и 18",
  result_limit: "Превышен лимит результата; выберите меньше схем",
  insufficient_privilege: "Недостаточно прав на каталоги",
  operation_unavailable: "Операция временно недоступна",
  internal_error: "Внутренняя ошибка",
  metadata_conflict: "Конфигурация изменилась; снимок не опубликован",
  source_not_found: "Источник удалён; снимок не опубликован",
  retention_limit: "Достигнут лимит20 снимков; удалите ненужные",
  collection_busy: "Сбор уже выполняется",
  worker_failed: "Worker завершился без результата",
};
