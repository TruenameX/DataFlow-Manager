import { Lakehouse } from "./Lakehouse";
import { PartitionCatalog } from "./PartitionCatalog";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { FileText, Folder, FolderOpen, RefreshCw, X } from "lucide-react";
import { request } from "../../api/client";
import { ErrorBox } from "../../components/ui";
import type { Connection } from "./Manager";

const knownFormats = ["csv", "jsonl", "json", "parquet", "orc", "avro", "xlsx"];
const codecs: Record<string, string[]> = {
  parquet: ["snappy", "zstd", "none"],
  orc: ["zstd", "snappy", "uncompressed"],
};
type Entry = {
  path: string;
  directory?: boolean;
  size?: number;
  mtime?: number;
  last_modified?: string;
};
type Listing = {
  items: (Entry & { key?: string })[];
  prefixes?: string[];
  cursor?: string | null;
};
type Result = {
  status?: string;
  error_category?: string;
  id?: string;
  sheets?: string[];
  rows?: Record<string, unknown>[];
};
type Props = {
  source: Connection;
  availableFormats?: string[];
  target?: boolean;
  onSaved: (id: string) => void;
};
const basename = (path: string) =>
  path.replace(/\/$/, "").split("/").at(-1) ?? "";
const extension = (path: string) =>
  basename(path).split(".").at(-1)?.toLowerCase() ?? "";
const modified = (entry: Entry) =>
  entry.last_modified
    ? Date.parse(entry.last_modified)
    : entry.mtime == null
      ? 0
      : entry.mtime < 1e11
        ? entry.mtime * 1000
        : entry.mtime;
const size = (bytes?: number) =>
  bytes == null
    ? "—"
    : bytes >= 1048576
      ? (bytes / 1048576).toFixed(1) + " МБ"
      : bytes.toLocaleString() + " Б";

export function StorageExplorer({
  source,
  target,
  onSaved,
  availableFormats,
}: Props) {
  const formats = knownFormats.filter(
    (f) => !availableFormats || availableFormats.includes(f),
  );
  const cache = useQueryClient();
  const s3 = source.connector_id === "s3";
  const roots = s3
    ? ((source.configuration.prefixes as string[] | undefined) ?? [""])
    : [""];
  const rootName = String(
    source.configuration.bucket ?? source.configuration.root ?? source.name,
  );
  const [root, setRoot] = useState(roots[0]);
  const [current, setCurrent] = useState(roots[0]);
  const [listing, setListing] = useState<Listing>();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState("name");
  const [folder, setFolder] = useState("");
  const [files, setFiles] = useState<string[]>([]);
  const [preferredFormat, setFormat] = useState("csv");
  const format = formats.includes(preferredFormat)
    ? preferredFormat
    : (formats[0] ?? "");
  const [showCatalog, setShowCatalog] = useState(false);
  const [writing, setWriting] = useState(!!target);
  const [sheets, setSheets] = useState<string[]>();
  const [preview, setPreview] = useState<Result["rows"]>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState<unknown>();
  const active = useRef<AbortController | undefined>(undefined);
  useEffect(() => () => active.current?.abort(), []);
  const endpoint =
    "/api/v1/connections/" + encodeURIComponent(source.source_id) + "/";
  async function run<T extends Result>(
    operation: string,
    body: unknown,
    done: (value: T) => void,
  ) {
    if (busy) return;
    setBusy(true);
    setError(undefined);
    setNotice("");
    setPreview(undefined);
    const controller = new AbortController();
    active.current = controller;
    try {
      const result = await request<T>(
        endpoint + operation,
        "POST",
        body,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      if (result.status === "failed")
        setNotice(
          "Операция отклонена · " + (result.error_category ?? "ошибка"),
        );
      else done(result);
    } catch (e) {
      if (!controller.signal.aborted) setError(e);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  function open(path: string, cursor?: string | null) {
    const prefix = s3 ? path : path.replace(/\/$/, "");
    void run<Listing & Result>(
      "discover",
      { prefix, limit: 100, ...(cursor ? { cursor } : {}) },
      (result) => {
        setListing(result);
        setCurrent(prefix);
        setSearch("");
      },
    );
  }
  function select(paths: string[]) {
    setFolder("");
    setFiles(paths);
    setPreview(undefined);
    setSheets(undefined);
    setNotice("");
    const ext = extension(paths[0] ?? "");
    if (!files.length && formats.includes(ext)) setFormat(ext);
  }
  const entries: Entry[] = [
    ...(listing?.prefixes ?? []).map((path): Entry => ({
      path,
      directory: true,
    })),
    ...(listing?.items ?? []).map((item) => ({
      ...item,
      path: item.key ?? item.path,
    })),
  ]
    .filter(
      (item) =>
        item.path !== current &&
        (item.directory || !filter || extension(item.path) === filter) &&
        basename(item.path).toLowerCase().includes(search.toLowerCase()),
    )
    .sort(
      (a, b) =>
        Number(!!b.directory) - Number(!!a.directory) ||
        (sort === "size"
          ? (b.size ?? 0) - (a.size ?? 0)
          : sort === "time"
            ? modified(b) - modified(a)
            : 0) ||
        a.path.localeCompare(b.path),
    );
  const parts = current.slice(root.length).split("/").filter(Boolean);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "");
    const action = (event.nativeEvent as SubmitEvent).submitter?.getAttribute(
      "value",
    );
    if (!action) return;
    const options: Record<string, unknown> = {};
    for (const key of ["delimiter", "sheet", "compression"])
      if (read(key)) options[key] = read(key);
    for (const key of ["header_row", "min_column", "max_column", "max_row"])
      if (read(key)) options[key] = Number(read(key));
    if (read("spreadsheet_safe")) options.spreadsheet_safe = true;
    const columns = read("columns").trim();
    const filters = read("filters").trim();
    let parsed, partitionFilters;
    try {
      parsed = columns ? JSON.parse(columns) : null;
      partitionFilters = filters ? JSON.parse(filters) : {};
      if (
        (columns && (!Array.isArray(parsed) || !parsed.length)) ||
        !partitionFilters ||
        typeof partitionFilters !== "object" ||
        Array.isArray(partitionFilters) ||
        Object.values(partitionFilters).some(
          (value) => value !== null && typeof value !== "string",
        )
      )
        throw new Error();
    } catch {
      setNotice(
        "Проверьте JSON. Для схемы нужен массив полей, для фильтра — объект.",
      );
      return;
    }
    const body = {
      name: writing ? read("destination") : folder || files[0],
      format,
      options,
      ...(writing
        ? {
            ...(read("rowsPerFile")
              ? { max_rows_per_file: Number(read("rowsPerFile")) }
              : {}),
            partition_columns: read("partitions")
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
          }
        : {
            ...(folder ? { pattern: read("pattern") } : { files }),
            partition_columns: Object.keys(partitionFilters),
            partition_filters: partitionFilters,
          }),
      columns: parsed,
      ...(action === "metadata"
        ? { sample_data_read: !writing && !parsed }
        : {}),
    };
    void run(action, body, (result) => {
      if (action === "preview") setPreview(result.rows ?? []);
      if (action === "sheets") setSheets(result.sheets ?? []);
      if (action === "metadata" && result.id) {
        for (const name of ["metadata-history", "connection-snapshots"])
          void cache.invalidateQueries({ queryKey: [name, source.source_id] });
        onSaved(result.id);
        setNotice("Снимок Dataset сохранён");
      }
    });
  }
  const lake = source.connector_id === "local_fs";
  const Catalog = lake ? Lakehouse : PartitionCatalog;
  const catalogAvailable = (lake || source.connector_id === "hdfs") && !writing;
  const header = (
    <>
      {" "}
      <div className="storage-heading">
        <h3>
          <FolderOpen size="1.3em" />
          Storage Explorer
        </h3>
        {target === undefined && (
          <select
            aria-label="Роль Dataset"
            value={writing ? "target" : "source"}
            disabled={busy}
            onChange={(e) => {
              setWriting(e.target.value === "target");
              setShowCatalog(false);
              select([]);
            }}
          >
            <option value="source">Источник</option>
            <option value="target">Назначение</option>
          </select>
        )}
      </div>
      {catalogAvailable && (
        <div className="actions">
          <button
            type="button"
            disabled={busy}
            aria-pressed={!showCatalog}
            onClick={() => setShowCatalog(false)}
          >
            Файлы
          </button>
          <button
            type="button"
            disabled={busy}
            aria-pressed={showCatalog}
            onClick={() => setShowCatalog(true)}
          >
            {lake ? "Lakehouse" : "Каталог партиций"}
          </button>
        </div>
      )}
    </>
  );
  if (catalogAvailable && showCatalog)
    return (
      <section
        className="storage-explorer connector-card"
        aria-label="Storage Explorer"
      >
        {header}
        <Catalog
          key={source.source_id + source.revision}
          source={source}
          onSaved={onSaved}
        />
      </section>
    );
  return (
    <section
      className="storage-explorer connector-card"
      aria-label="Storage Explorer"
    >
      {header}
      <fieldset disabled={busy}>
        {!writing && (
          <>
            <nav aria-label="Путь в хранилище" className="storage-crumbs">
              {roots.length > 1 && (
                <select
                  aria-label="Разрешённый prefix"
                  value={root}
                  onChange={(e) => {
                    setRoot(e.target.value);
                    setCurrent(e.target.value);
                    setListing(undefined);
                    select([]);
                  }}
                >
                  {roots.map((r) => (
                    <option key={r} value={r}>
                      {r || "/"}
                    </option>
                  ))}
                </select>
              )}
              <button onClick={() => open(root)}>
                {rootName}
                {root ? " / " + root : ""}
              </button>
              {parts.map((part, i) => (
                <button
                  key={i}
                  onClick={() =>
                    open(
                      root + parts.slice(0, i + 1).join("/") + (s3 ? "/" : ""),
                    )
                  }
                >
                  / {part}
                </button>
              ))}
              <button onClick={() => open(current)}>
                <RefreshCw size="1em" />
                {listing ? "Обновить список" : "Открыть каталог"}
              </button>
            </nav>
            {!listing ? (
              <p className="muted">
                Откройте каталог, чтобы увидеть файлы. Выбор файла не читает его
                содержимое.
              </p>
            ) : (
              <>
                <div className="storage-tools">
                  <input
                    aria-label="Поиск файлов"
                    placeholder="Найти на странице"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                  <select
                    aria-label="Фильтр формата"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  >
                    <option value="">Все форматы</option>
                    {formats.map((f) => (
                      <option key={f} value={f}>
                        {f.toUpperCase()}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Сортировка файлов"
                    value={sort}
                    onChange={(e) => setSort(e.target.value)}
                  >
                    <option value="name">По имени</option>
                    <option value="size">Сначала крупные</option>
                    <option value="time">Сначала новые</option>
                  </select>
                </div>
                <div className="storage-files" aria-label="Каталоги и файлы">
                  {!entries.length && <p>Нет совпадений на странице.</p>}
                  {entries.map((item) =>
                    item.directory ? (
                      <button
                        className="storage-folder"
                        key={item.path}
                        onClick={() => open(item.path)}
                      >
                        <Folder size="1.15em" />
                        <bdi>{basename(item.path)}</bdi>
                      </button>
                    ) : (
                      <div key={item.path} className="storage-item">
                        <label>
                          <input
                            type="checkbox"
                            aria-label={item.path}
                            checked={files.includes(item.path)}
                            disabled={
                              (files.length >= 250 ||
                                (knownFormats.includes(extension(item.path)) &&
                                  !formats.includes(extension(item.path)))) &&
                              !files.includes(item.path)
                            }
                            onChange={(e) =>
                              select(
                                e.target.checked
                                  ? [...files, item.path]
                                  : files.filter((f) => f !== item.path),
                              )
                            }
                          />
                          <FileText size="1.15em" />
                          <bdi>{basename(item.path)}</bdi>
                        </label>
                        <small>
                          {extension(item.path).toUpperCase()} ·{" "}
                          {size(item.size)}
                          {modified(item)
                            ? " · " +
                              new Date(modified(item)).toLocaleString("ru-RU", {
                                dateStyle: "short",
                                timeStyle: "short",
                              })
                            : ""}
                        </small>
                        <details>
                          <summary>Сведения</summary>
                          <pre className="connector-json">
                            {JSON.stringify(item, null, 2)}
                          </pre>
                        </details>
                      </div>
                    ),
                  )}
                </div>
                {listing.cursor && (
                  <button onClick={() => open(current, listing.cursor)}>
                    Следующая страница
                  </button>
                )}
              </>
            )}
            {current && listing && (
              <button
                onClick={() => {
                  select([]);
                  setFolder(current.replace(/\/$/, "") + "/");
                }}
              >
                Выбрать каталог целиком
              </button>
            )}
            {!!files.length && (
              <details className="storage-selection">
                <summary>Выбрано файлов · {files.length}</summary>
                {files.length >= 250 && <p>Достигнут лимит 250 файлов</p>}
                {files.map((path) => (
                  <button
                    key={path}
                    onClick={() => select(files.filter((f) => f !== path))}
                    aria-label={"Исключить " + path}
                  >
                    <bdi>{path}</bdi>
                    <X size="1em" />
                  </button>
                ))}
                <button onClick={() => select([])}>Снять выделение</button>
              </details>
            )}
          </>
        )}
        {!format && <p role="alert">Нет доступных форматов Dataset.</p>}
        {!!format && (writing || folder || files.length > 0) && (
          <form
            className="connector-form"
            onSubmit={submit}
            onChange={() => {
              setPreview(undefined);
              setNotice("");
            }}
            key={writing ? "write" : "read"}
          >
            <h3>{writing ? "Новый Dataset" : "Настройка чтения"}</h3>
            {folder && (
              <label>
                Маска файлов в {folder} и вложенных каталогах
                <input
                  key={format}
                  name="pattern"
                  maxLength={128}
                  required
                  defaultValue={"*." + format}
                />
              </label>
            )}
            {writing && (
              <label>
                Новый каталог или prefix
                <input
                  name="destination"
                  required
                  pattern=".+/"
                  maxLength={1024}
                  placeholder="exports/run/"
                  defaultValue={root}
                />
              </label>
            )}
            <label>
              Формат Dataset
              <select
                value={format}
                onChange={(e) => {
                  setFormat(e.target.value);
                  setSheets(undefined);
                }}
              >
                {formats.map((f) => (
                  <option key={f} value={f}>
                    {f.toUpperCase()}
                  </option>
                ))}
              </select>
            </label>
            {format === "csv" && (
              <label>
                Разделитель
                <select name="delimiter">
                  <option value=",">Запятая</option>
                  <option value=";">Точка с запятой</option>
                  <option value="|">Черта</option>
                  <option value={"\t"}>Табуляция</option>
                </select>
              </label>
            )}
            {writing && format === "csv" && (
              <label className="storage-check">
                <input type="checkbox" name="spreadsheet_safe" />
                Экспорт для электронных таблиц с защитой от формул
              </label>
            )}
            {writing && codecs[format] && (
              <label>
                Сжатие
                <select key={format} name="compression">
                  {codecs[format].map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </label>
            )}
            {format === "xlsx" && writing && (
              <label>
                Имя листа
                <input name="sheet" maxLength={31} placeholder="Data" />
              </label>
            )}
            {format === "xlsx" && !writing && (
              <>
                <button
                  type="submit"
                  value="sheets"
                  disabled={files.length !== 1}
                  formNoValidate
                >
                  Прочитать список листов
                </button>
                <label>
                  Лист Excel
                  {sheets ? (
                    <select name="sheet">
                      {sheets.map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                  ) : (
                    <input name="sheet" placeholder="Единственный видимый" />
                  )}
                </label>
                <label>
                  Строка заголовков
                  <input
                    name="header_row"
                    type="number"
                    min="1"
                    max="10001"
                    defaultValue="1"
                  />
                </label>
                <label>
                  Последняя строка
                  <input name="max_row" type="number" min="1" max="10001" />
                </label>
                <label>
                  Первый столбец
                  <input name="min_column" type="number" min="1" max="256" />
                </label>
                <label>
                  Последний столбец
                  <input name="max_column" type="number" min="1" max="256" />
                </label>
              </>
            )}
            <label>
              Схема полей (JSON)
              <textarea
                name="columns"
                required={writing}
                maxLength={32768}
                placeholder={
                  '[{"name":"id","data_type":"integer","nullable":false}]'
                }
              />
            </label>
            {writing ? (
              <>
                <label>
                  Ключи партиций через запятую
                  <input name="partitions" placeholder="year, month" />
                </label>
                <label>
                  Максимум строк в файле
                  <input
                    name="rowsPerFile"
                    type="number"
                    min={1}
                    max={10000}
                    step={1}
                    placeholder="По размеру пакета"
                  />
                </label>
                <p className="muted">
                  В каждой партиции пакет делится на части part-00000,
                  part-00001 и далее. Публикация завершается записью
                  _manifest.json.
                </p>
              </>
            ) : (
              <label>
                Фильтр партиций (JSON)
                <input name="filters" placeholder={'{"year":"2026"}'} />
              </label>
            )}
            <p className="muted">
              {writing
                ? "Снимок описывает новое назначение. Запись без перезаписи требует разрешения и явного запуска ETL."
                : "Preview Data показывает до 20 строк первого выбранного файла, до 64 КиБ. Без явной схемы сохранение разрешает чтение встроенной схемы или ограниченного образца. Образец может не отражать всю структуру. Снимок не содержит строки и не фиксирует содержимое файлов."}
            </p>
            <div className="actions">
              {!writing && (
                <button type="submit" value="preview">
                  Preview Data
                </button>
              )}
              <button className="primary" type="submit" value="metadata">
                {writing ? "Сохранить назначение" : "Создать снимок Dataset"}
              </button>
            </div>
          </form>
        )}
      </fieldset>
      {busy && <p role="status">Выполняется запрос…</p>}
      {error !== undefined && <ErrorBox error={error} />}
      {notice && <p role="status">{notice}</p>}
      {preview && (
        <article aria-label="Предпросмотр данных">
          <div className="storage-heading">
            <h3>Preview Data · {preview.length}</h3>
            <button onClick={() => setPreview(undefined)}>
              Закрыть просмотр
            </button>
          </div>
          <pre className="connector-json">
            {JSON.stringify(preview, null, 2)}
          </pre>
        </article>
      )}
    </section>
  );
}
