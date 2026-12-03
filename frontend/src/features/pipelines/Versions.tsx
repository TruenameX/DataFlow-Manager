import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Dialog, ErrorBox } from "../../components/ui";
import { pipelineApi, downloadPipeline, downloadJson } from "./api";
import type { Pipeline } from "./types";
import { useSession } from "../../stores/workspace";
export function Versions({
  pipeline,
  onClose,
  onRestore,
}: {
  pipeline: Pipeline;
  onClose: () => void;
  onRestore: (p: Pipeline) => void;
}) {
  const q = useQuery({
    queryKey: ["pipeline-versions", pipeline.id],
    queryFn: () => pipelineApi.versions(pipeline.id),
    retry: false,
  });
  const [left, setLeft] = useState(1);
  const [right, setRight] = useState(pipeline.latest_version ?? 1);
  const [result, setResult] = useState<unknown>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [restore, setRestore] = useState<number>();
  async function run(
    f: () => Promise<unknown>,
    message = "Спецификация потока получена",
  ) {
    setBusy(true);
    setError(undefined);
    try {
      setResult(await f());
      useSession.getState().log("success", message);
    } catch (e) {
      setError(e);
      useSession.getState().log("error", "Операция версии потока не выполнена");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title="Версии и спецификация" onClose={onClose}>
      <p>
        Версии неизменяемы. Структурная валидность не гарантирует будущего
        исполнения на данных.
      </p>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Версия</th>
              <th>Создана</th>
              <th>Действия</th>
            </tr>
          </thead>
          <tbody>
            {q.data?.map((v) => {
              const n = v.version ?? v.number ?? 0;
              return (
                <tr key={n}>
                  <td>{n}</td>
                  <td>{new Date(v.created_at).toLocaleString()}</td>
                  <td>
                    <div className="actions">
                      <button disabled={busy} onClick={() => setRestore(n)}>
                        Восстановить в draft
                      </button>
                      <button
                        disabled={busy}
                        onClick={() =>
                          void run(() => pipelineApi.plan(pipeline.id, n))
                        }
                      >
                        Logical Plan
                      </button>
                      <button
                        disabled={busy}
                        onClick={() =>
                          void run(async () => {
                            const plan = await pipelineApi.plan(pipeline.id, n);
                            downloadJson(plan, `pipeline-plan-v${n}`);
                            return plan;
                          }, "Логический план потока экспортирован")
                        }
                      >
                        Скачать план
                      </button>
                      <button
                        disabled={busy}
                        onClick={() =>
                          void run(() => pipelineApi.preview(pipeline.id, n))
                        }
                      >
                        SQL Preview
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="pipeline-field-row">
        <label>
          Слева
          <input
            type="number"
            min="1"
            value={left}
            onChange={(e) => setLeft(Number(e.target.value))}
          />
        </label>
        <label>
          Справа
          <input
            type="number"
            min="1"
            value={right}
            onChange={(e) => setRight(Number(e.target.value))}
          />
        </label>
        <button
          disabled={busy}
          onClick={() =>
            void run(
              () => pipelineApi.compare(pipeline.id, left, right),
              "Сравнение версий потока завершено",
            )
          }
        >
          Сравнить версии
        </button>
      </div>
      <div className="actions">
        {["json", "markdown", "svg"].map((f) => (
          <button
            key={f}
            onClick={() =>
              void run(
                () => downloadPipeline(pipeline.id, f),
                "Определение потока экспортировано",
              )
            }
          >
            Экспорт {f.toUpperCase()}
          </button>
        ))}
      </div>
      {restore !== undefined && (
        <section className="error-box">
          <p>
            Заменить текущий draft структурой версии {restore}? Несохранённые
            изменения будут потеряны.
          </p>
          <button onClick={() => setRestore(undefined)}>Отмена</button>
          <button
            disabled={busy}
            onClick={() =>
              void run(async () => {
                const p = await pipelineApi.restore(
                  pipeline.id,
                  pipeline.revision,
                  restore,
                );
                onRestore(p);
                setRestore(undefined);
                return { message: "Версия восстановлена в новый draft" };
              }, "Версия потока восстановлена в новый черновик")
            }
          >
            Восстановить
          </button>
        </section>
      )}
      {busy && <p role="status">Загрузка…</p>}
      {Boolean(q.error || error) && <ErrorBox error={error || q.error} />}
      <p>
        SQL Preview: только просмотр. Cross-source операции представлены
        отдельными фрагментами. Исполнение отсутствует.
      </p>
      {result !== undefined && (
        <button
          onClick={() =>
            void navigator.clipboard
              .writeText(JSON.stringify(result, null, 2))
              .catch(setError)
          }
        >
          Копировать результат
        </button>
      )}
      {result !== undefined && (
        <pre className="pipeline-preview" tabIndex={0}>
          {JSON.stringify(result, null, 2)}
        </pre>
      )}
      <button onClick={onClose}>Закрыть</button>
    </Dialog>
  );
}
