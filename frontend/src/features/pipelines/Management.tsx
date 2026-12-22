import { request } from "../../api/client";
import type { Connection } from "../connectors/Manager";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { pipelineApi, downloadPipeline } from "./api";
import { queryClient, useSources } from "../../api/queries";
import { Dialog, ErrorBox } from "../../components/ui";
import { useSession } from "../../stores/workspace";
import { usePipelineUI } from "./store";
import {
  emptyLayout,
  type PipelineSummary,
  type GraphNode,
  type Binding,
} from "./types";
import { BindingPicker, SelectionSummary } from "./BindingPicker";
export const refreshPipelines = () =>
  queryClient.invalidateQueries({ queryKey: ["pipelines"] });
export function PipelineExplorer() {
  const q = useQuery({
    queryKey: ["pipelines"],
    queryFn: pipelineApi.list,
    retry: false,
  });
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  return (
    <>
      <div className="panel-title">
        <strong>ПОТОКИ ДАННЫХ</strong>
        <button
          aria-label="Каталог потоков"
          onClick={() => navigate("/pipelines")}
        >
          ＋
        </button>
      </div>
      <div className="explorer-search">
        <input
          aria-label="Поиск потоков в Explorer"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      {q.data
        ?.filter((p) => p.name.toLowerCase().includes(search.toLowerCase()))
        .map((p) => (
          <button
            className="pipeline-explorer-item"
            key={p.id}
            onClick={() => navigate("/pipelines/" + p.id)}
          >
            {p.name}
            <small>
              {p.node_count} узлов · {p.state}
            </small>
          </button>
        ))}
      {q.error && <ErrorBox error={q.error} />}
    </>
  );
}
export function PipelineCatalog() {
  const sources = useSources();
  const connections = useQuery({
    queryKey: ["connections"],
    queryFn: () => request<Connection[]>("/api/v1/connections"),
    retry: false,
  });
  const q = useQuery({
    queryKey: ["pipelines"],
    queryFn: pipelineApi.list,
    retry: false,
  });
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const [state, setState] = useState("");
  const [sort, setSort] = useState("updated");
  const [params, setParams] = useSearchParams();
  const selection = params.get("selection");
  const source = params.get("source");
  const fromCatalog = params.has("selection");
  const [create, setCreate] = useState(fromCatalog);
  function closeCreate() {
    setCreate(false);
    if (fromCatalog) setParams({}, { replace: true });
  }
  const seed = useQuery({
    queryKey: ["partition-source", source, selection],
    enabled: create && fromCatalog,
    retry: false,
    queryFn: async () => {
      if (!selection || !source) throw new Error();
      const b = await pipelineApi.binding(source, selection, 0);
      if (
        b.snapshot_id !== selection ||
        b.source_id !== source ||
        !(
          (b.connector_id === "hdfs" && b.file_spec?.hdfs_selection) ||
          (b.connector_id === "local_fs" && b.file_spec?.lakehouse_spec)
        )
      )
        throw new Error();
      return b;
    },
  });
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [remove, setRemove] = useState<PipelineSummary>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [imported, setImported] = useState<Record<string, unknown>>();
  const [bindings, setBindings] = useState<
    Record<
      string,
      { source_id: string; snapshot_id: string; object_index: number }
    >
  >({});
  async function run(action: () => Promise<unknown>) {
    setError(undefined);
    setBusy(true);
    try {
      await action();
      await refreshPipelines();
    } catch (e) {
      setError(e);
      useSession.getState().log("error", "Операция потока не выполнена");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="page pipeline-catalog">
      <div className="page-heading">
        <div>
          <h1>Потоки данных</h1>
          <p>
            Проектирование ETL · без исполнения и чтения пользовательских данных
          </p>
        </div>
        <div className="actions">
          <button onClick={() => setCreate(true)}>Создать поток</button>
          <label className="button">
            Импорт JSON
            <input
              type="file"
              accept=".json,application/json"
              className="file-input"
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                if (f.size > 2_000_000) {
                  setError(new Error());
                  return;
                }
                try {
                  const v = JSON.parse(await f.text());
                  if (
                    !v ||
                    typeof v !== "object" ||
                    typeof v.name !== "string" ||
                    !Array.isArray(v.definition?.nodes) ||
                    v.definition.nodes.length > 200 ||
                    !Array.isArray(v.definition.edges) ||
                    v.definition.edges.length > 400 ||
                    !v.definition.nodes.every(
                      (n: unknown) =>
                        !!n &&
                        typeof n === "object" &&
                        typeof (n as GraphNode).id === "string" &&
                        typeof (n as GraphNode).type === "string" &&
                        typeof (n as GraphNode).label === "string",
                    )
                  )
                    throw new Error();
                  setImported(v);
                  setName(v.name ?? "Импортированный поток");
                  setBindings({});
                } catch {
                  setError(new Error());
                }
                e.target.value = "";
              }}
            />
          </label>
          <button onClick={() => void q.refetch()}>Обновить</button>
        </div>
      </div>
      {Boolean(error) && <ErrorBox error={error} />}
      <div className="catalog-toolbar">
        <input
          aria-label="Поиск потоков"
          placeholder="Поиск по названию и описанию"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          aria-label="Фильтр состояния потоков"
          value={state}
          onChange={(e) => setState(e.target.value)}
        >
          <option value="">Все состояния</option>
          {["VALID", "INVALID", "REVIEW_REQUIRED"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select
          aria-label="Сортировка потоков"
          value={sort}
          onChange={(e) => setSort(e.target.value)}
        >
          <option value="updated">По дате изменения</option>
          <option value="name">По названию</option>
        </select>
      </div>
      {q.isLoading ? (
        <p>Загрузка…</p>
      ) : q.error ? (
        <ErrorBox error={q.error} />
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Название</th>
                <th>Состояние</th>
                <th>Узлы / ошибки</th>
                <th>Версия</th>
                <th>Изменён</th>
                <th>Связанные источники</th>
                <th>Действия</th>
              </tr>
            </thead>
            <tbody>
              {q.data
                ?.filter(
                  (p) =>
                    (!state || p.state === state) &&
                    [p.name, p.description].some((v) =>
                      v.toLowerCase().includes(search.toLowerCase()),
                    ),
                )
                .sort((a, b) =>
                  sort === "name"
                    ? a.name.localeCompare(b.name)
                    : b.updated_at.localeCompare(a.updated_at),
                )
                .map((p) => (
                  <tr key={p.id}>
                    <td>
                      <button
                        className="link"
                        onClick={() => navigate("/pipelines/" + p.id)}
                      >
                        {p.name}
                      </button>
                      <small>{p.description}</small>
                    </td>
                    <td>{p.state}</td>
                    <td>
                      {p.node_count} / {p.error_count}
                    </td>
                    <td>{p.latest_version ?? "—"}</td>
                    <td>{new Date(p.updated_at).toLocaleString()}</td>
                    <td>
                      {p.source_ids.length
                        ? p.source_ids.map((sourceId) => (
                            <div key={sourceId}>
                              {sources.data?.find(
                                (source) => source.id === sourceId,
                              )?.name ??
                                connections.data?.find(
                                  (connection) =>
                                    connection.source_id === sourceId,
                                )?.name ??
                                `Недоступное подключение (${sourceId})`}
                            </div>
                          ))
                        : "—"}
                    </td>
                    <td>
                      <div className="actions">
                        <button
                          onClick={() =>
                            void run(async () => {
                              const copy = await pipelineApi.duplicate(p.id);
                              useSession
                                .getState()
                                .log("success", "Поток дублирован");
                              navigate("/pipelines/" + copy.id);
                            })
                          }
                        >
                          Дублировать
                        </button>
                        <button
                          onClick={() =>
                            void run(async () => {
                              await downloadPipeline(p.id, "json");
                              useSession
                                .getState()
                                .log(
                                  "success",
                                  "Определение потока экспортировано",
                                );
                            })
                          }
                        >
                          Экспорт
                        </button>
                        <button onClick={() => setRemove(p)}>Удалить</button>
                      </div>
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
          {q.data?.length === 0 && (
            <div className="empty-state">
              <h2>Потоков пока нет</h2>
              <p>Создайте первый черновик и выберите сохранённые метаданные.</p>
            </div>
          )}
        </div>
      )}
      {create && (
        <Dialog title="Новый поток" onClose={closeCreate}>
          {fromCatalog &&
            (seed.error ? (
              <ErrorBox error={seed.error} />
            ) : seed.data ? (
              <SelectionSummary binding={seed.data} />
            ) : (
              <p>Проверка снимка…</p>
            ))}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void run(async () => {
                if (fromCatalog && !seed.data) return;
                const p = await pipelineApi.create({
                  name,
                  description,
                  ...(fromCatalog && seed.data ? sourceDraft(seed.data) : {}),
                });
                setCreate(false);
                navigate("/pipelines/" + p.id);
              });
            }}
          >
            <label>
              Название
              <input
                required
                maxLength={200}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label>
              Описание
              <textarea
                maxLength={2000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>
            <div className="actions">
              <button type="button" onClick={closeCreate}>
                Отмена
              </button>
              <button disabled={busy || (fromCatalog && !seed.data)}>
                Создать
              </button>
            </div>
          </form>
        </Dialog>
      )}
      {remove && (
        <Dialog title="Удалить поток?" onClose={() => setRemove(undefined)}>
          <p>
            Будет удалён поток «{remove.name}» и его версии. Внешние базы данных
            не изменяются.
          </p>
          <div className="actions">
            <button onClick={() => setRemove(undefined)}>Отмена</button>
            <button
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  await pipelineApi.delete(remove.id, remove.revision);
                  usePipelineUI.getState().close(remove.id);
                  useSession.getState().mark("pipeline:" + remove.id, false);
                  useSession
                    .getState()
                    .log("success", "Поток и его версии удалены");
                  setRemove(undefined);
                })
              }
            >
              Удалить
            </button>
          </div>
          {Boolean(error) && <ErrorBox error={error} />}
        </Dialog>
      )}
      {imported && (
        <Dialog title="Импорт потока" onClose={() => setImported(undefined)}>
          <p>
            Импорт не подключается к источникам. Идентификаторы исходных
            подключений не считаются доверенными. Для привязки используйте новый
            сохранённый снимок в Inspector после импорта.
          </p>
          <label>
            Название
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <p>
            Выберите явные соответствия. Несопоставленные привязки будут
            очищены.
          </p>
          {(imported.definition as { nodes: GraphNode[] }).nodes
            .filter((n) => ["Source", "Mapping", "Target"].includes(n.type))
            .map((n) => (
              <fieldset key={n.id}>
                <legend>
                  {n.label} · {n.type}
                </legend>
                <BindingPicker
                  binding={null}
                  target={n.type !== "Source"}
                  onChange={(b) =>
                    setBindings((old) => ({
                      ...old,
                      [n.id]: {
                        source_id: b.source_id,
                        snapshot_id: b.snapshot_id,
                        object_index: b.object_index,
                      },
                    }))
                  }
                />
                {bindings[n.id] && (
                  <p>
                    Соответствие выбрано ·{" "}
                    {bindings[n.id].snapshot_id.slice(0, 8)}
                  </p>
                )}
              </fieldset>
            ))}
          <div className="actions">
            <button onClick={() => setImported(undefined)}>Отмена</button>
            <button
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  const p = await pipelineApi.import({
                    name,
                    description: imported.description ?? "",
                    definition: imported.definition,
                    layout: imported.layout,
                    bindings: Object.entries(bindings).map(
                      ([node_id, ref]) => ({ node_id, ...ref }),
                    ),
                  });
                  setImported(undefined);
                  useSession
                    .getState()
                    .log(
                      "success",
                      "Поток импортирован как черновик; привязки требуют проверки",
                    );
                  navigate("/pipelines/" + p.id);
                })
              }
            >
              Импортировать как черновик
            </button>
          </div>
          {Boolean(error) && <ErrorBox error={error} />}
        </Dialog>
      )}
    </div>
  );
}

function sourceDraft(binding: Binding) {
  const node: GraphNode = {
    id: binding.file_spec?.lakehouse_spec ? "iceberg_source" : "hdfs_source",
    type: "Source",
    label: binding.file_spec?.lakehouse_spec ? "Iceberg" : "HDFS",
    config: { binding, columns: binding.columns.map((c) => c.id) },
  };
  return {
    definition: { format_version: 1 as const, nodes: [node], edges: [] },
    layout: { ...emptyLayout(), nodes: { [node.id]: { x: 40, y: 40 } } },
  };
}
