import { ApiError } from "../../api/client";
import type {
  Binding,
  Definition,
  Layout,
  Pipeline,
  PipelineSummary,
  RegistryNode,
  Validation,
  Version,
} from "./types";
const messages: Record<string, string> = {
  binding_unavailable:
    "Объект снимка недоступен. Выберите сохранённые метаданные заново.",
  invalid_definition: "Некорректная структура конфигурации потока",
  payload_too_large: "Превышен допустимый размер потока",
  definition_invalid: "Некорректная структура конфигурации потока",
  definition_limit: "Превышен лимит размера или сложности графа",
  pipeline_not_found: "Поток не найден",
  pipeline_conflict:
    "Поток изменён в другом окне. Обновите данные и сохраните свою копию.",
  revision_conflict:
    "Поток изменён в другом окне. Обновите данные и сохраните свою копию.",
  pipeline_version_not_found: "Версия не найдена",
  pipeline_invalid: "Спецификация содержит ошибки",
  validation_error: "Проверьте параметры потока",
  pipeline_limit: "Превышен лимит размера или сложности графа",
  operation_unavailable: "API или служебная БД временно недоступны",
  internal_error: "Операция не выполнена",
  snapshot_not_found: "Снимок удалён или недоступен",
  source_not_found: "Подключение удалено",
  browser_access_denied: "Доступ браузера отклонён",
  pipeline_name_conflict: "Название уже используется",
};
export class PipelineError extends ApiError {
  constructor(code: string) {
    super(code);
    this.message = messages[code] ?? "Операция не выполнена";
  }
}
export async function pipelineRequest<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  let r: Response;
  try {
    r = await fetch("/api/v1/pipelines" + path, {
      method,
      headers:
        body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new PipelineError("operation_unavailable");
  }
  if (!r.ok) {
    let v;
    try {
      v = await r.json();
    } catch {}
    throw new PipelineError(
      typeof v?.error?.code === "string" && v.error.code in messages
        ? v.error.code
        : "internal_error",
    );
  }
  return r.status === 204 ? (undefined as T) : r.json();
}
export const pipelineApi = {
  list: () => pipelineRequest<PipelineSummary[]>(""),
  get: (id: string) => pipelineRequest<Pipeline>("/" + id),
  registry: () => pipelineRequest<RegistryNode[]>("/registry"),
  create: (body: {
    name: string;
    description?: string;
    definition?: Definition;
    layout?: Layout;
  }) => pipelineRequest<Pipeline>("", "POST", body),
  save: (
    id: string,
    body: {
      expected_revision: number;
      name: string;
      description: string;
      definition: Definition;
      layout: Layout;
    },
  ) => pipelineRequest<Pipeline>("/" + id, "PATCH", body),
  delete: (id: string, revision: number) =>
    pipelineRequest<void>(`/${id}?expected_revision=${revision}`, "DELETE"),
  validate: (id: string, definition: Definition) =>
    pipelineRequest<Validation>(`/${id}/validate`, "POST", { definition }),
  binding: (source_id: string, snapshot_id: string, object_index: number) =>
    pipelineRequest<Binding>("/bindings", "POST", {
      source_id,
      snapshot_id,
      object_index,
    }),
  versions: (id: string) => pipelineRequest<Version[]>(`/${id}/versions`),
  version: (id: string, n: number) =>
    pipelineRequest<Version>(`/${id}/versions/${n}`),
  publish: (id: string, revision: number) =>
    pipelineRequest<Version>(`/${id}/versions`, "POST", {
      expected_revision: revision,
    }),
  restore: (id: string, revision: number, version: number) =>
    pipelineRequest<Pipeline>(`/${id}/restore`, "POST", {
      expected_revision: revision,
      version,
    }),
  duplicate: (id: string, name?: string) =>
    pipelineRequest<Pipeline>(`/${id}/duplicate`, "POST", name ? { name } : {}),
  compare: (id: string, left: number, right: number) =>
    pipelineRequest<unknown>(`/${id}/compare`, "POST", { left, right }),
  plan: (id: string, n: number) =>
    pipelineRequest<unknown>(`/${id}/versions/${n}/plan`),
  preview: (id: string, n: number) =>
    pipelineRequest<unknown>(`/${id}/versions/${n}/preview`),
  import: (body: unknown) => pipelineRequest<Pipeline>("/import", "POST", body),
};
export async function downloadPipeline(id: string, format: string) {
  const r = await fetch(`/api/v1/pipelines/${id}/export?format=${format}`, {
    cache: "no-store",
    credentials: "same-origin",
  });
  if (!r.ok) throw new PipelineError("internal_error");
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = "pipeline." + (format === "markdown" ? "md" : format);
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function downloadJson(value: unknown, name: string) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = name + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
