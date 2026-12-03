export interface Source {
  id: string;
  name: string;
  host: string;
  port: number;
  database: string;
  username: string;
  created_at: string;
  updated_at: string;
}
export type SourceInput = Pick<
  Source,
  "name" | "host" | "port" | "database" | "username"
> & { password: string };
export const categories = {
  success: "Подключение установлено",
  authentication_error: "Ошибка аутентификации",
  tls_error: "Ошибка TLS",
  network_policy_denied: "Запрещено политикой",
  timeout: "Время ожидания истекло",
  connection_error: "Подключение недоступно",
  dns_error: "Ошибка DNS",
  unknown_error: "Неизвестная ошибка",
  operation_unavailable: "Операция временно недоступна",
  network_error: "API недоступен",
  stale: "Результат устарел",
  running: "Выполняется",
  unchecked: "Не проверен",
} as const;
export type CheckCode = keyof typeof categories;
export interface CheckReply {
  status: "success" | "failed";
  error_category?: CheckCode;
}
const errors: Record<string, string> = {
  metadata_conflict: "Конфигурация источника изменилась",
  snapshot_not_found: "Снимок или объект не найден",
  retention_limit: "Достигнут лимит20 снимков; удалите ненужные",
  collection_busy: "Сбор уже выполняется или достигнут лимит операций",
  job_not_found: "Операция не найдена в текущем запуске",
  source_not_found: "Источник больше не существует",
  source_name_conflict: "Имя уже занято",
  validation_error: "Проверьте параметры формы",
  operation_unavailable: categories.operation_unavailable,
  network_error: categories.network_error,
  internal_error: "Внутренняя ошибка",
  browser_access_denied: "Доступ браузера отклонён",
  unsupported_media_type: "Неподдерживаемый формат запроса",
};
const fields = ["name", "host", "port", "database", "username", "password"];
export class ApiError extends Error {
  constructor(
    public code: string,
    public fields: string[] = [],
  ) {
    super(errors[code] ?? "Операция не выполнена");
  }
}
export async function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      signal,
      headers:
        body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError("network_error");
  }
  if (!response.ok) {
    let data;
    try {
      data = await response.json();
    } catch {}
    const code =
      typeof data?.error?.code === "string" && data.error.code in errors
        ? data.error.code
        : "internal_error";
    throw new ApiError(
      code,
      Array.isArray(data?.error?.fields)
        ? data.error.fields.filter(
            (f: unknown) => typeof f === "string" && fields.includes(f),
          )
        : [],
    );
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}
export const api = {
  list: (signal?: AbortSignal) =>
    request<Source[]>("/api/v1/sources", "GET", undefined, signal),
  get: (id: string, signal?: AbortSignal) =>
    request<Source>(
      `/api/v1/sources/${encodeURIComponent(id)}`,
      "GET",
      undefined,
      signal,
    ),
  create: (body: SourceInput) =>
    request<Source>("/api/v1/sources", "POST", body),
  patch: (id: string, body: Partial<SourceInput>) =>
    request<Source>(`/api/v1/sources/${id}`, "PATCH", body),
  delete: (id: string) => request<void>(`/api/v1/sources/${id}`, "DELETE"),
  check: (id: string) =>
    request<CheckReply>(`/api/v1/sources/${id}/check`, "POST"),
};
