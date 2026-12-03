import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSources } from "../../api/queries";
import { Dialog, ErrorBox } from "../../components/ui";
import { ApiError } from "../../api/client";
import { useSession } from "../../stores/workspace";
import { metadataApi, kinds, collectionErrors, type Snapshot } from "./api";
import { useMetadata } from "./store";
import { Inspector } from "./Inspector";
import { Comparison } from "./Comparison";
import { MetadataSearch } from "./Search";
export function MetadataWorkspace() {
  const sources = useSources();
  const ui = useMetadata();
  const client = useQueryClient();
  const log = useSession((s) => s.log);
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState("");
  const [schema, setSchema] = useState("");
  const [offset, setOffset] = useState(0);
  const [schemaDialog, setSchemaDialog] = useState(false);
  const [available, setAvailable] = useState<
    { name: string; accessible: boolean }[]
  >([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState<unknown>();
  const [starting, setStarting] = useState(false);
  const [compare, setCompare] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [remove, setRemove] = useState<Snapshot>();
  const jobId = ui.jobs[ui.source] ?? "";
  const job = useQuery({
    queryKey: ["metadata", "job", jobId],
    queryFn: () => metadataApi.job(jobId),
    enabled: !!jobId,
    retry: false,
    refetchInterval: (q) =>
      q.state.error ? false : q.state.data?.status === "running" ? 500 : false,
  });
  const history = useQuery({
    queryKey: ["metadata", "history", ui.source],
    queryFn: () => metadataApi.history(ui.source),
    enabled: !!ui.source,
    retry: false,
  });
  const snapshot =
    history.data?.find((s) => s.id === ui.snapshot) ?? history.data?.[0];
  const tab = ui.tabs.find((t) => t.key === ui.active);
  const rows = useQuery({
    queryKey: ["metadata", "list", snapshot?.id, search, schema, kind, offset],
    queryFn: () =>
      metadataApi.objects(snapshot!.id, {
        search,
        offset,
        limit: 100,
        ...(schema ? { schema } : {}),
        ...(kind ? { kind } : {}),
      }),
    enabled: !!snapshot && !tab,
    retry: false,
  });
  const running = starting || (!job.isError && job.data?.status === "running");
  useEffect(() => {
    setSchema("");
    setKind("");
    setSearch("");
    setOffset(0);
    setSchemaDialog(false);
    setError(undefined);
  }, [ui.source]);
  useEffect(() => {
    setSchema("");
    setKind("");
    setSearch("");
    setOffset(0);
  }, [snapshot?.id]);
  useEffect(() => {
    if (job.error instanceof ApiError && job.error.code === "job_not_found") {
      setError(job.error);
      ui.setJob(ui.source, "");
    }
  }, [job.error, jobId, ui.source]);
  useEffect(() => {
    if (
      sources.data &&
      ui.source &&
      !sources.data.some((s) => s.id === ui.source)
    )
      ui.selectSource("");
  }, [sources.data, ui.source]);
  useEffect(() => {
    const value = job.data;
    if (
      !value ||
      job.isError ||
      value.id !== jobId ||
      value.source_id !== ui.source ||
      value.status === "running" ||
      ui.handled[value.id]
    )
      return;
    ui.handleJob(value.id);
    if (value.status === "succeeded") {
      if (value.operation === "schemas") {
        setAvailable(value.result?.schemas ?? []);
        setSelected(
          (value.result?.schemas ?? [])
            .filter((s) => s.accessible && s.name === "public")
            .map((s) => s.name),
        );
        setSchemaDialog(true);
        log("success", "Список доступных схем загружен");
      } else {
        void client.invalidateQueries({
          queryKey: ["metadata", "history", value.source_id],
        });
        if (value.result) ui.selectSnapshot(value.result.id);
        log("success", "Снимок метаданных сохранён");
      }
    } else if (value.status === "failed")
      log(
        "error",
        "Сбор метаданных: " +
          (collectionErrors[value.error ?? ""] ?? "Операция не выполнена"),
      );
    else log("info", "Сбор метаданных отменён");
  }, [job.data, job.isError, jobId, ui.source]);
  async function start(discover: boolean) {
    if (!ui.source || running) return;
    setStarting(true);
    setError(undefined);
    try {
      const result = discover
        ? await metadataApi.discover(ui.source)
        : await metadataApi.collect(ui.source, selected);
      ui.setJob(ui.source, result.id);
      setSchemaDialog(false);
      log(
        "info",
        discover ? "Запрошен список схем" : "Запущен сбор метаданных",
      );
    } catch (e) {
      setError(e);
    } finally {
      setStarting(false);
    }
  }
  async function removeSnapshot() {
    if (!remove) return;
    try {
      await metadataApi.delete(remove.id);
      ui.tabs
        .filter((t) => t.snapshot === remove.id)
        .forEach((t) => ui.close(t.key));
      if (ui.snapshot === remove.id) ui.selectSnapshot("");
      client.removeQueries({ queryKey: ["metadata", "object", remove.id] });
      await client.invalidateQueries({ queryKey: ["metadata"] });
      setRemove(undefined);
      log("info", "Снимок метаданных удалён");
    } catch (e) {
      setError(e);
    }
  }
  const source = sources.data?.find((s) => s.id === ui.source);
  const stale =
    snapshot &&
    (snapshot.stale || snapshot.source_revision !== source?.updated_at);
  return (
    <section className="page metadata-page">
      <div className="page-heading">
        <div>
          <h1>Метаданные</h1>
          <p className="muted">
            Сохранённая структура PostgreSQL · без пользовательских записей
          </p>
        </div>
        <div className="actions">
          <button
            disabled={!ui.source || running}
            className="primary"
            onClick={() => void start(true)}
          >
            Загрузить / обновить
          </button>
          <button disabled={!snapshot} onClick={() => setCompare(true)}>
            Сравнить
          </button>
          <button disabled={!snapshot} onClick={() => setExporting(true)}>
            Экспорт
          </button>
        </div>
      </div>
      <MetadataSearch />
      <div className="metadata-toolbar">
        <label>
          Источник
          <select
            aria-label="Источник метаданных"
            value={ui.source}
            onChange={(e) => ui.selectSource(e.target.value)}
          >
            <option value="">Выберите источник</option>
            {sources.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} · {s.database}
              </option>
            ))}
          </select>
        </label>
        <label>
          Снимок
          <select
            aria-label="Снимок метаданных"
            value={snapshot?.id ?? ""}
            onChange={(e) => ui.selectSnapshot(e.target.value)}
          >
            <option value="">Нет снимка</option>
            {history.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {new Date(s.collected_at).toLocaleString()} ·{" "}
                {s.scope.join(", ")} · {s.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>
        {snapshot && (
          <button className="danger" onClick={() => setRemove(snapshot)}>
            Удалить снимок
          </button>
        )}
      </div>
      {sources.isError && <ErrorBox error={sources.error} />}{" "}
      {error != null && <ErrorBox error={error} />}{" "}
      {history.isError && ui.source && (
        <ErrorBox error={history.error} retry={() => void history.refetch()} />
      )}
      {job.isError && (
        <>
          <ErrorBox error={job.error} retry={() => void job.refetch()} />
          <p className="muted">
            Состояние операции не подтверждено. Получите его повторно; сетевой
            сбой не означает остановку сбора.
          </p>
        </>
      )}
      {running && (
        <div className="metadata-job" role="status">
          <span>
            Выполняется{" "}
            {job.data?.operation === "schemas"
              ? "получение схем"
              : "сбор каталогов"}{" "}
            · deadline60s, statement10s
          </span>
          <button
            disabled={!jobId}
            onClick={async () => {
              try {
                await metadataApi.cancel(jobId);
                await job.refetch();
              } catch (e) {
                setError(e);
              }
            }}
          >
            Отменить сбор
          </button>
          <small>
            Если атомарное сохранение уже началось, отмена может быть поздней.
          </small>
        </div>
      )}
      {job.data?.status === "failed" && (
        <div role="alert" className="error-box">
          {collectionErrors[job.data.error ?? ""] ?? "Операция не выполнена"}.
          Предыдущий снимок сохранён.
        </div>
      )}
      {snapshot && (
        <div className="metadata-snapshot-info">
          <span className={"badge " + (stale ? "error" : "neutral")}>
            {stale ? "Снимок устарел" : "Сохранённый снимок"}
          </span>
          <span>
            {new Date(snapshot.collected_at).toLocaleString()} · PostgreSQL{" "}
            {Math.floor(snapshot.server_version / 10000)} ·{" "}
            {snapshot.scope.join(", ")}
          </span>
          <small>
            Полнота: только видимые объекты; область не объединяется с другими
            снимками.
          </small>
        </div>
      )}
      {!ui.source ? (
        <div className="empty-state">
          <h2>Выберите PostgreSQL-источник</h2>
          <p>
            Загрузите структуру явно или просмотрите сохранённый снимок.
            Раскрытие дерева не подключается к исходной БД.
          </p>
        </div>
      ) : history.isPending ? (
        <p>Загрузка снимков…</p>
      ) : !snapshot && !history.isError ? (
        <div className="empty-state">
          <h2>Снимков пока нет</h2>
          <p>
            Нажмите «Загрузить / обновить», выберите доступные схемы и
            подтвердите сбор.
          </p>
        </div>
      ) : tab ? (
        <Inspector key={tab.key} tab={tab} />
      ) : (
        snapshot && (
          <>
            <div className="metadata-filters">
              <label>
                Поиск объектов и атрибутов
                <input
                  aria-label="Поиск метаданных"
                  value={search}
                  maxLength={200}
                  placeholder="Имя, атрибут, тип или комментарий…"
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setOffset(0);
                  }}
                />
              </label>
              <label>
                Схема
                <select
                  value={schema}
                  onChange={(e) => {
                    setSchema(e.target.value);
                    setOffset(0);
                  }}
                >
                  <option value="">Все схемы снимка</option>
                  {snapshot.scope.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
              <label>
                Тип объекта
                <select
                  value={kind}
                  onChange={(e) => {
                    setKind(e.target.value);
                    setOffset(0);
                  }}
                >
                  <option value="">Все типы</option>
                  {Object.entries(kinds).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {rows.isPending ? (
              <p>Загрузка объектов…</p>
            ) : rows.isError ? (
              <ErrorBox error={rows.error} retry={() => void rows.refetch()} />
            ) : (
              <>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Объект</th>
                        <th>Схема</th>
                        <th>Тип</th>
                        <th>Действие</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.data?.map((o) => (
                        <tr key={o.id}>
                          <td>
                            <button
                              className="link"
                              onClick={() =>
                                ui.open({
                                  source: ui.source,
                                  snapshot: snapshot.id,
                                  index: o.id,
                                  name: o.name,
                                })
                              }
                            >
                              {o.name}
                            </button>
                          </td>
                          <td className="mono">{o.schema}</td>
                          <td>{kinds[o.kind] ?? o.kind}</td>
                          <td>
                            <button
                              onClick={() =>
                                ui.open({
                                  source: ui.source,
                                  snapshot: snapshot.id,
                                  index: o.id,
                                  name: o.name,
                                })
                              }
                            >
                              Открыть
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {!rows.data?.length && <p>Видимые объекты не найдены.</p>}
                <div className="actions">
                  <button
                    disabled={!offset}
                    onClick={() => setOffset(offset - 100)}
                  >
                    Назад
                  </button>
                  <span>Страница {offset / 100 + 1}</span>
                  <button
                    disabled={rows.data?.length !== 100}
                    onClick={() => setOffset(offset + 100)}
                  >
                    Далее
                  </button>
                </div>
              </>
            )}
          </>
        )
      )}
      {schemaDialog && (
        <Dialog
          title="Область сбора метаданных"
          onClose={() => setSchemaDialog(false)}
        >
          <p>
            Выберите схемы. Только чтение системных каталогов; пользовательские
            записи не читаются. До5000 объектов /20000 строк каталогов /8MiB.
          </p>
          <div className="metadata-schema-list">
            {available.map((s) => (
              <label key={s.name}>
                <input
                  type="checkbox"
                  disabled={!s.accessible}
                  checked={selected.includes(s.name)}
                  onChange={(e) =>
                    setSelected(
                      e.target.checked
                        ? [...selected, s.name]
                        : selected.filter((n) => n !== s.name),
                    )
                  }
                />
                {s.name}
                {!s.accessible && <small>Нет USAGE</small>}
              </label>
            ))}
          </div>
          {!available.length && (
            <p>Доступные пользовательские схемы отсутствуют.</p>
          )}
          <div className="actions">
            <button
              className="primary"
              disabled={!selected.length || starting}
              onClick={() => void start(false)}
            >
              Собрать выбранные схемы
            </button>
            <button onClick={() => setSchemaDialog(false)}>Отмена</button>
          </div>
        </Dialog>
      )}
      {remove && (
        <Dialog
          title="Удалить снимок метаданных?"
          onClose={() => setRemove(undefined)}
        >
          <p>
            Снимок от {new Date(remove.collected_at).toLocaleString()} будет
            удалён из DataFlow Manager. Структура и данные внешней PostgreSQL не
            меняются. Предыдущий снимок станет актуальным.
          </p>
          <div className="actions">
            <button className="danger" onClick={() => void removeSnapshot()}>
              Удалить снимок
            </button>
            <button onClick={() => setRemove(undefined)}>Отмена</button>
          </div>
        </Dialog>
      )}
      {compare && (
        <Comparison source={ui.source} onClose={() => setCompare(false)} />
      )}
      {exporting && snapshot && (
        <ExportDialog
          snapshot={snapshot.id}
          index={tab?.index}
          onClose={() => setExporting(false)}
        />
      )}
    </section>
  );
}
function ExportDialog({
  snapshot,
  index,
  onClose,
}: {
  snapshot: string;
  index?: number;
  onClose: () => void;
}) {
  const [format, setFormat] = useState("json");
  const [sensitive, setSensitive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const [whole, setWhole] = useState(index === undefined);
  async function download() {
    setBusy(true);
    setError(false);
    try {
      const response = await fetch(
        `/api/v1/metadata/snapshots/${snapshot}/export`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          cache: "no-store",
          body: JSON.stringify({
            format,
            include_sensitive: sensitive,
            ...(!whole ? { object: index } : {}),
          }),
        },
      );
      if (!response.ok) throw new Error();
      const url = URL.createObjectURL(await response.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = "metadata." + (format === "markdown" ? "md" : format);
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      useSession.getState().log("success", "Метаданные экспортированы");
      onClose();
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title="Экспорт метаданных" onClose={onClose}>
      <p className="warning">
        Комментарии, default и определения могут содержать конфиденциальную
        информацию. По умолчанию они исключены. Credentials и пользовательские
        записи не экспортируются.
      </p>
      <label>
        Формат
        <select value={format} onChange={(e) => setFormat(e.target.value)}>
          <option value="json">JSON</option>
          <option value="csv">CSV — объекты/атрибуты</option>
          <option value="markdown">Markdown — документация</option>
        </select>
      </label>
      {index !== undefined && (
        <label>
          <input
            type="checkbox"
            checked={whole}
            onChange={(e) => setWhole(e.target.checked)}
          />
          Весь снимок (иначе выбранный объект)
        </label>
      )}
      <label>
        <input
          type="checkbox"
          checked={sensitive}
          onChange={(e) => setSensitive(e.target.checked)}
        />
        Я разрешаю включить потенциально чувствительные определения и
        комментарии
      </label>
      {error && <p role="alert">Экспорт не выполнен</p>}
      <div className="actions">
        <button
          className="primary"
          disabled={busy}
          onClick={() => void download()}
        >
          Скачать
        </button>
        <button onClick={onClose}>Отмена</button>
      </div>
    </Dialog>
  );
}
