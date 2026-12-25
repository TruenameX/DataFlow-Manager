import { ApiError } from "../../api/client";
import type { Attribute, Binding } from "../pipelines/types";

export const states: Record<string, string> = {
  PREPARING: "Подготовка",
  READY: "Подготовлен",
  QUEUED: "В очереди",
  VALIDATING: "Проверка готовности",
  RUNNING: "Выполняется",
  CANCEL_REQUESTED: "Запрошена отмена",
  COMMITTING: "Подтверждение записи / публикация",
  ACKNOWLEDGED: "Пакеты подтверждены",
  PUBLISHED: "Публикация подтверждена",
  PARTIAL_EFFECTS: "Подтверждены частичные эффекты",
  NO_EFFECT: "Эффекты не подтверждены",
  SUCCEEDED: "Завершён",
  FAILED: "Ошибка",
  CANCELLED: "Отменён",
  PARTIAL: "Частичный результат",
  IN_DOUBT: "Результат не определён",
  RECOVERY_REQUIRED: "Требуется восстановление",
  PENDING: "Ожидает",
  NOT_STARTED: "Не начат",
  LOADING: "Передача данных",
  COMMITTED: "Commit подтверждён",
  ROLLED_BACK: "Rollback подтверждён",
  INTERRUPTED: "Прерван",
  SKIPPED: "Не выполнялся",
};
export const terminal = new Set([
  "SUCCEEDED",
  "FAILED",
  "CANCELLED",
  "PARTIAL",
  "IN_DOUBT",
  "RECOVERY_REQUIRED",
  "READY",
]);
const messages: Record<string, string> = {
  operation_unavailable:
    "Исполнение недоступно. Проверьте запуск API с включённым execution profile.",
  execution_unavailable: "Служебное хранилище исполнения недоступно",
  execution_busy: "Очередь заполнена",
  execution_conflict: "Состояние изменилось. Обновите запуск.",
  execution_not_found: "Запуск не найден",
  unsupported_profile:
    "Операции или типы выходят за пределы поддерживаемого runtime profile",
  target_forbidden:
    "Запись запрещена. Явно разрешите таблицу назначения и режим загрузки.",
  target_confirmation_required: "Подтвердите каждое назначение",
  preparation_expired: "Подготовка устарела. Подготовьте версию заново.",
  source_changed: "Конфигурация подключения изменилась",
  source_missing: "Подключение удалено",
  invalid_version: "Сохранённая версия недоступна или содержит ошибки",
  invalid_request: "Проверьте параметры",
  invalid_limits: "Недопустимые ресурсные ограничения",
  validation_error: "Проверьте параметры запроса",
  recovery_required:
    "Запуски заблокированы до сверки результатов или подтверждения cleanup",
  schema_drift: "Структура объекта изменилась",
  insufficient_privilege: "Недостаточно прав на внешней системе",
  constraint_error: "Ограничение целевой таблицы отклонило загрузку",
  conversion_error: "Значение не прошло точное преобразование",
  timeout: "Достигнут лимит времени",
  cancelled: "Операция отменена",
  connection_error: "Подключение недоступно",
  network_policy_denied: "Сетевое назначение запрещено политикой",
  dns_error: "Ошибка разрешения имени",
  commit_unknown:
    "Подтверждение commit потеряно. Автоматический повтор запрещён.",
  rollback_unknown: "Результат rollback не подтверждён",
  cleanup_failed: "Очистка ресурсов не подтверждена",
  memory_limit: "Достигнут лимит памяти",
  disk_limit: "Достигнут лимит временного диска",
  row_limit: "Превышен допустимый размер строки",
  resource_limit: "Исчерпан ресурсный бюджет",
  duplicate_target_keys: "Во входе повторяются нормализованные ключи Upsert",
  worker_failed: "Worker завершился без подтверждённого результата",
  execution_failed: "Исполнение завершилось с ошибкой",
  service_database_forbidden:
    "Служебная БД не может использоваться как Source или Target",
  network_error: "API недоступен",
  internal_error: "Операция не выполнена",
  browser_access_denied: "Доступ браузера отклонён",
};
export function errorText(code: string | null) {
  return code
    ? Object.hasOwn(messages, code)
      ? messages[code]
      : "Операция завершилась с ошибкой"
    : "";
}
export class ExecutionError extends ApiError {
  constructor(code: string) {
    super(code);
    this.message = errorText(code);
  }
}
export async function executionRequest<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api/v1/execution" + path, {
      method,
      headers:
        body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ExecutionError("network_error");
  }
  if (!response.ok) {
    let value;
    try {
      value = await response.json();
    } catch {
      /* fixed projection */
    }
    throw new ExecutionError(
      typeof value?.error?.code === "string" &&
        Object.hasOwn(messages, value.error.code)
        ? value.error.code
        : "internal_error",
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
export interface Run {
  id: string;
  pipeline_id: string;
  pipeline_version_id: string;
  pipeline_name: string;
  version_number: number;
  state: string;
  error_code: string | null;
  cleanup_confirmed: boolean;
  specification_digest: string;
  metrics: Record<string, number>;
  readiness: {
    distributed?: import("./Backends").RemoteObservation;
    ready?: boolean;
    checked_at_unix?: number;
  };
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
  target_outcomes?: {
    node_id: string;
    state: string;
    rows_committed: number | null;
  }[];
}
export interface Stage {
  file_plan?: {
    iceberg?: {
      snapshot: string | null;
      schema_id: number;
      files: number;
      bytes: number;
      table_uuid: string;
      plan_hash: string;
    };
    selection?: {
      snapshot_id: string;
      parent_snapshot_id: string;
      partitions: number;
      files: number;
      bytes: number;
    };
  };
  id: string;
  kind: string;
  nodes: string[];
  dependencies: string[];
  output_schema: Attribute[];
  metrics_scope: string;
  data_movement?: string;
  batch_strategy?: string;
  load_mechanism?: string;
  pushdown_profile?: string;
}
export interface NativeLoadRecord {
  label: string;
  operation_id: string | null;
  submitted_rows: number;
  accepted_rows: number | null;
  rejected_rows: number | null;
  load_status: string;
  publication_status: string;
}

export interface Target {
  publication_strategy?: string;
  load_method?: string;
  batch_strategy?: { rows: number; bytes: number };
  effects?: {
    strategy: string;
    acknowledged_rows: number | null;
    created_objects: string[];
    published_objects: string[];
    partial: boolean;
    unknown: boolean;
    cleanup_confirmed: boolean | null;
    loads?: NativeLoadRecord[];
  };
  node_id: string;
  mapping_node: string;
  binding: Binding;
  mode: "append" | "upsert" | "create";
  conflict_keys: string[];
  update_columns: string[];
}
export interface ConnectionDescriptor {
  connector_id?: string;
  configuration?: Record<string, unknown>;
  name: string;
  host: string;
  port: number;
  database: string;
  revision: string;
}
export interface Plan {
  format_version: number;
  runtime: string;
  strategy: string;
  stages: Stage[];
  targets: Target[];
  limits: Record<string, number>;
  checks: string[];
  snapshot_scope: string;
  commit_scope: string;
  connections?: Record<string, ConnectionDescriptor>;
}
export interface Outcome {
  effects?: {
    strategy: string;
    acknowledged_rows: number | null;
    created_objects: string[];
    published_objects: string[];
    partial: boolean;
    unknown: boolean;
    cleanup_confirmed: boolean | null;
    loads?: NativeLoadRecord[];
  };
  node_id: string;
  state: string;
  rows_transferred: number;
  rows_committed: number | null;
  verification: string;
  backend_pid: number | null;
  error_code: string | null;
}
export interface NodeExecution {
  node_id: string;
  stage_id: string;
  state: string;
  metrics: { rows_returned?: number | null; grouped?: boolean };
}
export interface Event {
  run_id: string;
  sequence: number;
  code: string;
  description: string;
  stage_id: string | null;
  level: string;
  created_at: string;
}
export interface Permission {
  id: string;
  source_id: string;
  source_revision: string;
  schema: string;
  name: string;
  modes: string[];
}
export const executionApi = {
  capabilities: () =>
    executionRequest<{ enabled: boolean; admission_blocked: boolean }>(
      "/capabilities",
    ),
  list: (query: string) => executionRequest<Run[]>("/runs?" + query),
  get: (id: string) => executionRequest<Run>("/runs/" + id),
  plan: (id: string) => executionRequest<Plan>(`/runs/${id}/plan`),
  nodes: (id: string) => executionRequest<NodeExecution[]>(`/runs/${id}/nodes`),
  targets: (id: string) => executionRequest<Outcome[]>(`/runs/${id}/targets`),
  events: (id: string, after = 0) =>
    executionRequest<Event[]>(`/runs/${id}/events?after=${after}&limit=100`),
  prepare: (pipeline_id: string, version: number) =>
    executionRequest<Run>("/preparations", "POST", { pipeline_id, version }),
  prepareSpark: (pipeline_id: string, version: number, cluster: string) =>
    executionRequest<Run>("/backends/preparations", "POST", {
      pipeline_id,
      version,
      cluster,
    }),
  launch: (
    id: string,
    key: string,
    targets: string[],
    decision?: {
      cluster: string;
      operation: string;
      fingerprint: string;
      sources: string[];
    },
  ) =>
    executionRequest<Run>(`/runs/${id}/start`, "POST", {
      idempotency_key: key,
      confirmed_targets: targets,
      acknowledge_effects: true,
      ...(decision ? { export: decision } : {}),
    }),
  cancel: (id: string) => executionRequest<Run>(`/runs/${id}/cancel`, "POST"),
  permissions: () => executionRequest<Permission[]>("/permissions"),
  grant: (b: Binding, modes: string[]) =>
    executionRequest<Permission>("/permissions", "POST", {
      source_id: b.source_id,
      snapshot_id: b.snapshot_id,
      object_index: b.object_index,
      modes,
      confirm_destination: true,
    }),
  revoke: (id: string) =>
    executionRequest<void>("/permissions/" + id, "DELETE"),
};
