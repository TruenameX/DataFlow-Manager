import { api, ApiError, categories, type Source } from "../api/client";
import { queryClient } from "../api/queries";
import { useSession } from "../stores/workspace";
const running = new Set<string>();
export async function runCheck(source: Source) {
  if (running.has(source.id)) return;
  running.add(source.id);
  const start = performance.now();
  const version = source.updated_at;
  useSession
    .getState()
    .check(source.id, { code: "running", version, at: Date.now() });
  try {
    const reply = await api.check(source.id);
    // Re-read the server version: PATCH from any client invalidates the association.
    const latest = await api.get(source.id);
    if (!useSession.getState().checks[source.id]) return;
    queryClient.setQueryData(["source", source.id], latest);
    const code =
      latest.updated_at !== version
        ? "stale"
        : reply.status === "success"
          ? "success"
          : reply.error_category && reply.error_category in categories
            ? reply.error_category
            : "unknown_error";
    useSession
      .getState()
      .check(source.id, {
        code,
        version,
        at: Date.now(),
        duration: performance.now() - start,
      });
    useSession
      .getState()
      .log(
        code === "success" ? "success" : "error",
        code === "success"
          ? "Проверка подключения завершена успешно"
          : "Проверка подключения завершена: " + code,
      );
  } catch (error) {
    if (!useSession.getState().checks[source.id]) return;
    const code =
      error instanceof ApiError && error.code === "operation_unavailable"
        ? "operation_unavailable"
        : error instanceof ApiError && error.code === "network_error"
          ? "network_error"
          : "unknown_error";
    useSession
      .getState()
      .check(source.id, {
        code,
        version,
        at: Date.now(),
        duration: performance.now() - start,
      });
    useSession.getState().log("error", "Проверка подключения не выполнена");
  } finally {
    running.delete(source.id);
  }
}
