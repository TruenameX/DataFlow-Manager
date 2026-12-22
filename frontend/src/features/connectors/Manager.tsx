import { PartitionCatalog } from "./PartitionCatalog";
import { StorageExplorer } from "./StorageExplorer";
import { isStorage, storageReady } from "./storage";
import { useState, useRef, useEffect, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "../../api/client";
import { ErrorBox } from "../../components/ui";

type Property = {
  type?: string;
  title?: string;
  default?: unknown;
  enum?: string[];
  const?: unknown;
  anyOf?: Property[];
};
type Schema = { properties: Record<string, Property>; required?: string[] };
type Descriptor = {
  connector_id: string;
  name: string;
  category: string;
  status: string;
  driver_available: boolean;
  available_formats?: string[];
  supported_versions: string[];
  authentication_methods: string[];
  configuration_schema: Schema;
  authentication_schema: Schema;
  capabilities: Record<string, { supported: boolean; reason: string }>;
  storage_capabilities?: Record<string, boolean>;
  limitations: string[];
};
export type Connection = {
  source_id: string;
  connector_id: string;
  name: string;
  revision: string;
  configuration: Record<string, unknown>;
  read_enabled: boolean;
};
type Snapshot = { id: string; collected_at: string; completeness: string };
type Dataset = {
  name: string;
  kind: string;
  path?: string[][];
  columns: {
    id?: string;
    name: string;
    data_type: string;
    native_type?: string;
    nullable: boolean;
    nullability_known?: boolean;
    universal_type?: unknown;
    identity?: string;
    generated?: string;
  }[];
  unique_keys?: unknown[];
  constraints?: unknown[];
  native_metadata?: Record<string, unknown>;
  format?: string;
  file_spec?: Record<string, unknown>;
};
type Saved = {
  id?: string;
  source_id?: string;
  source_revision?: string;
  format_version?: number;
  payload: { objects: Dataset[] };
};
type DiscoveryItem = {
  name?: string;
  key?: string;
  schema?: string;
  schema_name?: string;
  database?: string;
  database_name?: string;
  catalog?: string;
  kind?: string;
  object_type?: string;
  engine?: string;
  size?: number;
};
type Discovery = {
  items?: DiscoveryItem[];
  prefixes?: string[];
  bucket?: string;
  prefix?: string;
  cursor?: string | null;
};
const base = "/api/v1";

export function nativeDatasetPath(object: {
  name?: string;
  path?: string[][];
  schema?: string;
  database?: string;
  catalog?: string;
}) {
  return (
    object.path?.map((part) => part[1]).join(" / ") ||
    [object.catalog, object.database, object.schema, object.name]
      .filter(Boolean)
      .join(" / ")
  );
}

export function AnalyticalMetadata({
  value,
}: {
  value: Record<string, unknown>;
}) {
  const sections: [string, string[]][] = [
    [
      "Distribution",
      [
        "distribution",
        "distribution_policy",
        "distribution_keys",
        "segmentation",
        "primary_index",
        "primary_index_semantics",
      ],
    ],
    [
      "Partitions",
      [
        "partitions",
        "partitioning",
        "partition_key",
        "partition_keys",
        "partition_definitions",
        "partition_expression",
        "partition_group_expression",
      ],
    ],
    [
      "Storage",
      [
        "storage",
        "storage_model",
        "storage_mode",
        "storage_options",
        "engine",
        "compression",
        "orientation",
        "column_encodings",
      ],
    ],
    ["Projections", ["projections", "projection_columns"]],
    ["Table Model", ["table_model", "key_columns", "keys_semantics"]],
  ];
  return (
    <>
      {sections.map(([title, keys]) => {
        const present = keys.filter(
          (key) =>
            Object.prototype.hasOwnProperty.call(value, key) &&
            value[key] !== undefined &&
            value[key] !== null &&
            (!Array.isArray(value[key]) ||
              (value[key] as unknown[]).length > 0) &&
            (typeof value[key] !== "object" ||
              Object.keys(value[key] as object).length > 0),
        );
        if (!present.length) return null;
        return (
          <details key={title} aria-label={title}>
            <summary>{title}</summary>
            <pre className="connector-json">
              {JSON.stringify(
                Object.fromEntries(present.map((key) => [key, value[key]])),
                null,
                2,
              )}
            </pre>
          </details>
        );
      })}
    </>
  );
}

function exportSnapshot(snapshot: string, saved: Saved) {
  // Only the saved metadata DTO is exported. Connection/form/credential state
  // never participates, and this action never requests an external system.
  const blob = new Blob([JSON.stringify(saved, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `dataflow-metadata-${snapshot}.json`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function ForeignKeys({ value }: { value: unknown }) {
  if (!Array.isArray(value) || !value.length)
    return (
      <p className="muted">Сведения о FK не представлены в этом снимке.</p>
    );
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>Связь</th>
            <th>Поля</th>
            <th>Назначение</th>
          </tr>
        </thead>
        <tbody>
          {value.map((raw, index) => {
            const row =
              raw && typeof raw === "object"
                ? (raw as Record<string, unknown>)
                : {};
            const reference = row.references as
              Record<string, unknown> | null | undefined;
            const columns = Array.isArray(row.columns)
              ? row.columns.join(", ")
              : String(row.column_name ?? "—");
            const destination = reference
              ? [reference.database, reference.schema, reference.table]
                  .filter(Boolean)
                  .join(" / ")
              : [
                  row.referenced_database,
                  row.referenced_schema,
                  row.referenced_table,
                ]
                  .filter(Boolean)
                  .join(" / ");
            const targetColumns = Array.isArray(reference?.columns)
              ? reference.columns.join(", ")
              : row.referenced_column;
            return (
              <tr key={index}>
                <td>{String(row.name ?? row.constraint_name ?? "FK")}</td>
                <td>{columns}</td>
                <td>
                  {destination || "Неизвестно / недоступно"}
                  {targetColumns ? ` (${String(targetColumns)})` : ""}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function ConnectorManager() {
  const cache = useQueryClient();
  const catalog = useQuery({
    queryKey: ["connectors"],
    queryFn: () => request<Descriptor[]>(base + "/connectors"),
    retry: false,
  });
  const connections = useQuery({
    queryKey: ["connections"],
    queryFn: () => request<Connection[]>(base + "/connections"),
    retry: false,
  });
  const [search, setSearch] = useState("");
  const [type, setType] = useState("");
  const [active, setActive] = useState("");
  const [auth, setAuth] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [notice, setNotice] = useState("");
  const generation = useRef(0);
  useEffect(
    () => () => {
      generation.current++;
    },
    [],
  );
  const [explorer, setExplorer] = useState<Discovery>();
  const [prefix, setPrefix] = useState("");
  const [objectSearch, setObjectSearch] = useState("");
  const [datasetName, setDatasetName] = useState("");
  const [schemaName, setSchemaName] = useState("");
  const [databaseName, setDatabaseName] = useState("");
  const [snapshot, setSnapshot] = useState("");
  const [objectIndex, setObjectIndex] = useState(0);
  const [offlineSearch, setOfflineSearch] = useState("");
  const [compareSource, setCompareSource] = useState("");
  const [compareSnapshot, setCompareSnapshot] = useState("");
  const [compareIndex, setCompareIndex] = useState(0);
  const [comparison, setComparison] = useState<unknown>();
  const chosen = catalog.data?.find((c) => c.connector_id === type);
  const source = connections.data?.find((c) => c.source_id === active);
  const isFile = isStorage(source?.connector_id);
  const legacyDiscovery = !isFile || source?.connector_id === "s3";
  const live =
    !isFile || (source && storageReady(source.connector_id, catalog.data));
  const history = useQuery({
    queryKey: ["connection-snapshots", active],
    queryFn: () =>
      request<Snapshot[]>(`${base}/connections/${active}/snapshots`),
    enabled: !!active,
    retry: false,
  });
  const saved = useQuery({
    queryKey: ["connector-snapshot", snapshot],
    queryFn: () => request<Saved>(`${base}/connector-snapshots/${snapshot}`),
    enabled: !!snapshot,
    retry: false,
  });
  const compareHistory = useQuery({
    queryKey: ["connection-snapshots", compareSource],
    queryFn: () =>
      request<Snapshot[]>(`${base}/connections/${compareSource}/snapshots`),
    enabled: !!compareSource,
    retry: false,
  });
  const compareSaved = useQuery({
    queryKey: ["connector-snapshot", compareSnapshot],
    queryFn: () =>
      request<Saved>(`${base}/connector-snapshots/${compareSnapshot}`),
    enabled: !!compareSnapshot,
    retry: false,
  });
  const inspected = saved.data?.payload.objects[objectIndex];
  function selectConnection(value: string) {
    generation.current++;
    setBusy(false);
    setActive(value);
    setSnapshot("");
    setObjectIndex(0);
    setExplorer(undefined);
    setPrefix("");
    setDatasetName("");
    setSchemaName("");
    setDatabaseName("");
    setError(undefined);
    setNotice("");
    setObjectSearch("");
    setOfflineSearch("");
    setComparison(undefined);
  }
  function selectDiscovered(item: DiscoveryItem) {
    setDatasetName(item.name ?? item.key ?? "");
    setSchemaName(item.schema ?? item.schema_name ?? "");
    setDatabaseName(item.database ?? item.database_name ?? "");
    setNotice(
      "Dataset выбран. Для подключения и сохранения снимка нажмите «Сохранить снимок Dataset».",
    );
  }
  function discoveryBody(cursor?: string | null) {
    return {
      limit: 50,
      ...(cursor ? { cursor } : {}),
      ...(source?.connector_id !== "clickhouse" && prefix ? { prefix } : {}),
    };
  }
  async function action(operation: string, body?: unknown) {
    const token = ++generation.current;
    setBusy(true);
    setError(undefined);
    setNotice("");
    try {
      const result = await request<Record<string, unknown>>(
        `${base}/connections/${active}/${operation}`,
        "POST",
        body,
      );
      if (token !== generation.current) return;
      if (operation === "check")
        setNotice(
          result.status === "success"
            ? "Подключение установлено"
            : `Проверка: ${String(result.error_category)}`,
        );
      else if (result.status === "failed")
        setNotice(`Обнаружение: ${String(result.error_category)}`);
      else setExplorer(result as Discovery);
    } catch (e) {
      if (token === generation.current) setError(e);
    } finally {
      if (token === generation.current) setBusy(false);
    }
  }
  async function compare() {
    const token = ++generation.current;
    setBusy(true);
    setError(undefined);
    setComparison(undefined);
    try {
      const result = await request<unknown>(
        `${base}/connector-snapshots/compare`,
        "POST",
        {
          left_snapshot: snapshot,
          right_snapshot: compareSnapshot,
          left_index: objectIndex,
          right_index: compareIndex,
        },
      );
      if (token === generation.current) setComparison(result);
    } catch (e) {
      if (token === generation.current) setError(e);
    } finally {
      if (token === generation.current) setBusy(false);
    }
  }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    if (!chosen) return;
    const configuration: Record<string, unknown> = {};
    for (const [name, prop] of Object.entries(
      chosen.configuration_schema.properties,
    )) {
      const raw = String(data.get("config-" + name) ?? "");
      if (prop.const !== undefined) configuration[name] = prop.const;
      else if (prop.type === "integer" || prop.type === "number")
        configuration[name] = Number(raw);
      else if (prop.type === "boolean") configuration[name] = raw === "on";
      else if (prop.type === "array")
        configuration[name] = raw.split("\n").map((p) => p.trim());
      else if (raw !== "") configuration[name] = raw;
    }
    const credentials: Record<string, string> = {};
    for (const name of Object.keys(chosen.authentication_schema.properties)) {
      const value = data.get("auth-" + name);
      if (typeof value === "string" && value) credentials[name] = value;
    }
    let token = ++generation.current;
    setBusy(true);
    setError(undefined);
    try {
      const key = data.get("auth-private_key");
      if (key instanceof File && key.size) {
        if (key.size > 32768) throw new Error("key_size");
        credentials.private_key = await key.text();
        if (token !== generation.current) return;
      }
      const result = await request<Connection>(base + "/connections", "POST", {
        connector_id: type,
        connector_config_version: 1,
        name: String(data.get("name")),
        description: String(data.get("description")),
        configuration,
        authentication_method: auth || chosen.authentication_methods[0],
        credentials,
        read_enabled: true,
      });
      if (token !== generation.current) return;
      form.reset();
      setType("");
      selectConnection(result.source_id);
      token = generation.current;
      setNotice(
        "Подключение сохранено. Запись запрещена до отдельного разрешения назначения.",
      );
      await cache.invalidateQueries({ queryKey: ["connections"] });
      await cache.invalidateQueries({ queryKey: ["sources"] });
    } catch (e) {
      if (token === generation.current) setError(e);
    } finally {
      // Credentials never enter query cache/preferences/output; clear DOM fields.
      form
        .querySelectorAll<HTMLInputElement>(
          'input[type="password"],input[type="file"]',
        )
        .forEach((input) => {
          input.value = "";
        });
      Object.keys(credentials).forEach((key) => {
        credentials[key] = "";
      });
      if (token === generation.current) setBusy(false);
    }
  }
  async function collect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const token = ++generation.current;
    setBusy(true);
    setError(undefined);
    try {
      const columns = String(data.get("columns") ?? "").trim();
      const body = {
        name: String(data.get("dataset")),
        format:
          source?.connector_id === "s3" ? String(data.get("format")) : null,
        columns: columns ? JSON.parse(columns) : null,
        sample_data_read: data.get("sample") === "on",
        manifest_key: String(data.get("manifest") ?? "").trim() || null,
        schema_name: String(data.get("schema_name") ?? "").trim() || null,
        database: String(data.get("database_name") ?? "").trim() || null,
      };
      const result = await request<{
        id?: string;
        status?: string;
        error_category?: string;
      }>(`${base}/connections/${active}/metadata`, "POST", body);
      if (token !== generation.current) return;
      if (result.id) {
        setSnapshot(result.id);
        setObjectIndex(0);
        setOfflineSearch("");
        setComparison(undefined);
        await cache.invalidateQueries({
          queryKey: ["connection-snapshots", active],
        });
        setNotice("Неизменяемый снимок сохранён");
      } else setNotice(`Сбор: ${result.error_category ?? result.status}`);
    } catch (e) {
      if (token === generation.current) setError(e);
    } finally {
      if (token === generation.current) setBusy(false);
    }
  }
  return (
    <section className="page connector-manager">
      <div className="page-heading">
        <div>
          <div className="eyebrow">DATA INTEGRATION</div>
          <h1>Коннекторы</h1>
          <p className="muted">
            Возможности, подключения и Dataset. Запись по умолчанию запрещена.
          </p>
        </div>
      </div>
      {(error ?? catalog.error ?? connections.error) && (
        <ErrorBox error={error ?? catalog.error ?? connections.error} />
      )}
      {notice && (
        <p role="status" className="badge neutral">
          {notice}
        </p>
      )}
      <label>
        Поиск коннекторов
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Название или категория"
        />
      </label>
      <div className="connector-cards">
        {catalog.data
          ?.filter((c) =>
            `${c.name} ${c.category}`
              .toLowerCase()
              .includes(search.toLowerCase()),
          )
          .map((c) => (
            <article className="connector-card" key={c.connector_id}>
              <h2>{c.name}</h2>
              <p>
                {c.category} ·{" "}
                {c.driver_available
                  ? "Драйвер доступен"
                  : "Драйвер не установлен"}
              </p>
              <p className="muted">
                {c.status === "available"
                  ? "Доступен"
                  : c.status === "not_verified"
                    ? "NOT VERIFIED — профиль не подтверждён"
                    : "Разработка и техническая проверка"}{" "}
                · Версии:{" "}
                {c.supported_versions.join(", ") || "приёмка продолжается"}
              </p>
              <details>
                <summary>Возможности и ограничения</summary>
                <ul>
                  {Object.entries(c.capabilities).map(([name, value]) => (
                    <li key={name}>
                      {name}:{" "}
                      {value.supported
                        ? "доступно в контексте операции"
                        : value.reason}
                    </li>
                  ))}
                </ul>
                {c.storage_capabilities && (
                  <section>
                    <h3>Хранилище до разрешения записи</h3>
                    <ul>
                      {Object.entries(c.storage_capabilities).map(
                        ([key, enabled]) => (
                          <li key={key}>
                            {key} ·{" "}
                            {enabled ? "доступно" : "недоступно в этом профиле"}
                          </li>
                        ),
                      )}
                    </ul>
                  </section>
                )}
                {c.limitations.map((l) => (
                  <p key={l}>{l}</p>
                ))}
              </details>
              <button
                disabled={
                  !c.driver_available || c.status !== "available" || busy
                }
                onClick={() => {
                  setType(c.connector_id);
                  setAuth(c.authentication_methods[0]);
                }}
              >
                Создать подключение {c.name}
              </button>
            </article>
          ))}
      </div>
      {chosen && chosen.status === "available" && chosen.driver_available && (
        <form className="connector-form" onSubmit={create} key={type}>
          <h2>Новое подключение · {chosen.name}</h2>
          <label>
            Название
            <input name="name" required maxLength={255} autoComplete="off" />
          </label>
          <label>
            Описание
            <input name="description" maxLength={2000} />
          </label>
          {Object.entries(chosen.configuration_schema.properties).map(
            ([name, prop]) =>
              prop.const !== undefined ? (
                <p key={name}>
                  {name === "tls"
                    ? "TLS: проверка сертификата и имени сервера обязательна"
                    : `${name}: ${String(prop.const)}`}
                </p>
              ) : (
                <label key={name}>
                  {type === "local_fs" && name === "root"
                    ? "Зарегистрированный корень (псевдоним)"
                    : name}
                  {prop.type === "boolean" ? (
                    <input
                      name={"config-" + name}
                      type="checkbox"
                      defaultChecked={prop.default === true}
                    />
                  ) : prop.enum ? (
                    <select
                      name={"config-" + name}
                      defaultValue={String(prop.default ?? prop.enum[0])}
                    >
                      {prop.enum.map((v) => (
                        <option key={v}>{v}</option>
                      ))}
                    </select>
                  ) : prop.type === "array" ? (
                    <textarea
                      name={"config-" + name}
                      defaultValue={
                        Array.isArray(prop.default)
                          ? prop.default.join("\n")
                          : ""
                      }
                      placeholder="Разрешённые prefixes, каждый с / на конце"
                    />
                  ) : (
                    <input
                      name={"config-" + name}
                      type={
                        ["integer", "number"].includes(prop.type ?? "")
                          ? "number"
                          : "text"
                      }
                      step={prop.type === "number" ? "any" : undefined}
                      defaultValue={String(prop.default ?? "")}
                      required={chosen.configuration_schema.required?.includes(
                        name,
                      )}
                      autoComplete="off"
                    />
                  )}
                </label>
              ),
          )}
          {type === "sftp" && (
            <p className="muted">
              Укажите заранее проверенный отпечаток SHA256 SSH-сервера. Для
              ключевой аутентификации выберите файл приватного ключа до 32 КиБ.
            </p>
          )}
          {type === "hdfs" && (
            <p className="muted">
              Доступен только утверждённый серверный профиль с проверкой TLS.
            </p>
          )}
          <label>
            Аутентификация
            <select value={auth} onChange={(e) => setAuth(e.target.value)}>
              {chosen.authentication_methods.map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          {Object.keys(chosen.authentication_schema.properties)
            .filter((name) => {
              if (type === "sftp")
                return (
                  name === "username" ||
                  (auth === "private_key"
                    ? ["private_key", "passphrase"].includes(name)
                    : name === "password")
                );
              return name !== "session_token" || auth === "session_token";
            })
            .map((name) => (
              <label key={name}>
                {name}
                <input
                  name={"auth-" + name}
                  type={name === "private_key" ? "file" : "password"}
                  required={
                    chosen.authentication_schema.required?.includes(name) ||
                    (type === "sftp" && name !== "passphrase")
                  }
                  autoComplete="new-password"
                />
              </label>
            ))}
          <div className="actions">
            <button className="primary" disabled={busy}>
              Сохранить подключение
            </button>
            <button type="button" onClick={() => setType("")}>
              Отмена
            </button>
          </div>
        </form>
      )}
      <h2>Подключения</h2>
      <label>
        Активное подключение
        <select
          value={active}
          onChange={(e) => selectConnection(e.target.value)}
        >
          <option value="">Выберите подключение</option>
          {connections.data?.map((c) => (
            <option
              key={c.source_id}
              value={c.source_id}
              disabled={c.connector_id === "teradata"}
            >
              {c.name} · {c.connector_id}
            </option>
          ))}
        </select>
      </label>
      {source && source.connector_id !== "teradata" && (
        <>
          <div className="toolbar">
            <button
              disabled={busy || !live}
              onClick={() => void action("check")}
            >
              Проверить подключение
            </button>
            {legacyDiscovery &&
              live &&
              source.connector_id !== "postgresql" && (
                <button
                  disabled={busy}
                  onClick={() => void action("discover", discoveryBody())}
                >
                  Обнаружить Dataset
                </button>
              )}
          </div>
          <p className="muted">
            Ревизия {source.revision} · Чтение{" "}
            {source.read_enabled ? "разрешено" : "запрещено"} · Write
            default-deny
          </p>
          {isFile &&
            (live && source.read_enabled ? (
              <StorageExplorer
                key={source.source_id + source.revision}
                source={source}
                availableFormats={
                  catalog.data?.find(
                    (p) => p.connector_id === source.connector_id,
                  )?.available_formats
                }
                onSaved={(id) => {
                  setSnapshot(id);
                  setObjectIndex(0);
                  setOfflineSearch("");
                  setComparison(undefined);
                  setNotice("");
                }}
              />
            ) : (
              <>
                <p role="alert">
                  Активные операции недоступны. Откройте сохранённый снимок.
                </p>
                {source.connector_id === "hdfs" && (
                  <div className="storage-explorer connector-card">
                    <PartitionCatalog
                      key={source.source_id + source.revision}
                      source={source}
                      onSaved={(id) => {
                        setSnapshot(id);
                        setObjectIndex(0);
                        setOfflineSearch("");
                        setComparison(undefined);
                        setNotice("");
                      }}
                    />
                  </div>
                )}
              </>
            ))}
          {legacyDiscovery &&
            live &&
            source.connector_id !== "postgresql" &&
            source.connector_id !== "clickhouse" && (
              <label>
                {source.connector_id === "s3"
                  ? "Разрешённый prefix"
                  : source.connector_id === "mssql"
                    ? "Схема для обнаружения (пусто — схема подключения)"
                    : "Префикс имени Dataset"}
                <input
                  value={prefix}
                  disabled={busy}
                  aria-label={
                    source.connector_id === "s3"
                      ? "Разрешённый prefix"
                      : source.connector_id === "mssql"
                        ? "Схема для обнаружения (пусто — схема подключения)"
                        : "Префикс имени Dataset"
                  }
                  onChange={(e) => {
                    setPrefix(e.target.value);
                    setExplorer(undefined);
                  }}
                />
                <button
                  disabled={busy}
                  onClick={() => void action("discover", discoveryBody())}
                >
                  {source.connector_id === "s3"
                    ? "Открыть prefix"
                    : "Найти Dataset"}
                </button>
              </label>
            )}
          {explorer !== undefined && (
            <button
              disabled={busy || !explorer.cursor}
              onClick={() =>
                void action("discover", discoveryBody(explorer.cursor))
              }
            >
              Следующая страница Dataset
            </button>
          )}
          {explorer !== undefined && (
            <section aria-label="Обнаруженные Dataset">
              <p className="muted">
                Объекты загружаются только по вашему запросу, по 50 на странице.
                Выбор строки не выполняет сбор метаданных или чтение данных.
              </p>
              <label>
                Фильтр объектов на странице
                <input
                  value={objectSearch}
                  onChange={(e) => setObjectSearch(e.target.value)}
                />
              </label>
              {!!explorer.prefixes?.length && (
                <div className="actions">
                  {explorer.prefixes.map((item) => (
                    <button
                      key={item}
                      disabled={busy}
                      onClick={() => {
                        setPrefix(item);
                        setExplorer(undefined);
                        setDatasetName(item);
                        setNotice(
                          "Prefix выбран; нажмите «Открыть prefix» для явного обнаружения объектов.",
                        );
                      }}
                    >
                      {item}
                    </button>
                  ))}
                </div>
              )}
              <div className="pipeline-object-list">
                {explorer.items
                  ?.filter((item) =>
                    [
                      item.name,
                      item.key,
                      item.schema,
                      item.database,
                      item.database_name,
                    ]
                      .filter(Boolean)
                      .join(" ")
                      .toLocaleLowerCase()
                      .includes(objectSearch.toLocaleLowerCase()),
                  )
                  .map((item, index) => {
                    const path = [
                      explorer.bucket,
                      item.database ?? item.database_name,
                      item.schema ?? item.schema_name,
                      item.name ?? item.key,
                    ]
                      .filter(Boolean)
                      .join(" / ");
                    return (
                      <button
                        key={path + index}
                        disabled={busy}
                        onClick={() => selectDiscovered(item)}
                      >
                        {path}
                        <small>
                          {item.kind ??
                            item.object_type ??
                            item.engine ??
                            "object"}
                          {item.size !== undefined
                            ? ` · ${item.size} bytes`
                            : ""}
                        </small>
                      </button>
                    );
                  })}
              </div>
              {!explorer.items?.length && !explorer.prefixes?.length && (
                <p className="muted">В доступной области объекты не найдены.</p>
              )}
              <details>
                <summary>Native результат обнаружения</summary>
                <pre className="connector-json">
                  {JSON.stringify(explorer, null, 2)}
                </pre>
              </details>
            </section>
          )}
          {legacyDiscovery && live && source.connector_id !== "postgresql" && (
            <form className="connector-form" onSubmit={collect}>
              <h3>
                {isFile
                  ? "Совместимость S3 · отдельный объект или manifest v1"
                  : "Явный сбор метаданных"}
              </h3>
              <label>
                Имя таблицы / object key / новый dataset prefix
                <input
                  name="dataset"
                  required
                  value={datasetName}
                  onChange={(e) => setDatasetName(e.target.value)}
                />
              </label>
              {["oracle", "mssql", "greenplum", "vertica"].includes(
                source.connector_id,
              ) && (
                <label>
                  Схема (пусто — схема подключения)
                  <input
                    name="schema_name"
                    autoComplete="off"
                    value={schemaName}
                    onChange={(e) => setSchemaName(e.target.value)}
                  />
                </label>
              )}
              {[
                "mssql",
                "mysql",
                "mariadb",
                "clickhouse",
                "greenplum",
                "teradata",
                "vertica",
                "starrocks",
              ].includes(source.connector_id) && (
                <label>
                  Database (пусто — база подключения)
                  <input
                    name="database_name"
                    autoComplete="off"
                    value={databaseName}
                    onChange={(e) => setDatabaseName(e.target.value)}
                  />
                </label>
              )}
              {source.connector_id === "s3" && (
                <>
                  <label>
                    Формат
                    <select name="format" aria-label="Формат">
                      <option>parquet</option>
                      <option>csv</option>
                      <option>jsonl</option>
                    </select>
                  </label>
                  <label>
                    Manifest key для набора файлов (необязательно)
                    <input name="manifest" />
                  </label>
                  <label>
                    Явная схема полей (JSON)
                    <textarea
                      name="columns"
                      placeholder={
                        '[{"name":"id","data_type":"integer","nullable":false}]'
                      }
                    />
                  </label>
                  <label>
                    <input name="sample" type="checkbox" />
                    Определить схему по образцу: разрешить чтение до 64 KiB
                    пользовательских данных
                  </label>
                  <p className="muted">
                    Определённая по образцу схема может не описывать весь набор
                    данных; строки образца не сохраняются.
                  </p>
                  <p className="muted">
                    Parquet: структурный footer. CSV/JSONL: явная схема; строки
                    образца не читаются автоматически. Новый prefix
                    заканчивается /.
                  </p>
                </>
              )}
              <button disabled={busy}>Сохранить снимок Dataset</button>
            </form>
          )}
          <label>
            Offline-снимок
            <select
              value={snapshot}
              disabled={busy}
              onChange={(e) => {
                setSnapshot(e.target.value);
                setObjectIndex(0);
                setOfflineSearch("");
                setComparison(undefined);
              }}
            >
              <option value="">Выберите сохранённый снимок</option>
              {history.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {new Date(s.collected_at).toLocaleString()} · {s.completeness}
                </option>
              ))}
            </select>
          </label>
          {(history.error ?? saved.error) && (
            <ErrorBox error={history.error ?? saved.error} />
          )}
          {saved.data && (
            <>
              <div className="toolbar">
                <button onClick={() => exportSnapshot(snapshot, saved.data!)}>
                  Экспорт сохранённого снимка JSON
                </button>
              </div>
              <label>
                Поиск в сохранённом снимке
                <input
                  value={offlineSearch}
                  onChange={(e) => {
                    const search = e.target.value;
                    setOfflineSearch(search);
                    setObjectIndex(
                      saved.data!.payload.objects.findIndex((object) =>
                        nativeDatasetPath(object)
                          .toLocaleLowerCase()
                          .includes(search.toLocaleLowerCase()),
                      ),
                    );
                    setComparison(undefined);
                  }}
                />
              </label>
              <label>
                Объект сохранённого снимка
                <select
                  value={objectIndex}
                  disabled={busy}
                  onChange={(e) => {
                    setObjectIndex(Number(e.target.value));
                    setComparison(undefined);
                  }}
                >
                  {objectIndex < 0 && (
                    <option value={-1}>Объекты не найдены</option>
                  )}
                  {saved.data.payload.objects
                    .map((object, index) => ({ object, index }))
                    .filter(({ object }) =>
                      nativeDatasetPath(object)
                        .toLocaleLowerCase()
                        .includes(offlineSearch.toLocaleLowerCase()),
                    )
                    .map(({ object, index }) => (
                      <option key={index} value={index}>
                        {nativeDatasetPath(object)} · {object.kind}
                      </option>
                    ))}
                </select>
              </label>
              <p className="muted">
                Offline Object Inspector: снимок неизменяемый. Внешнее
                подключение и чтение записей не выполняются.
              </p>
            </>
          )}
          {inspected &&
            ((o: Dataset) => (
              <article
                className="connector-card"
                aria-label="Offline Object Inspector"
              >
                <h3>{nativeDatasetPath(o)}</h3>
                <p>
                  {o.kind} · {o.format?.toUpperCase()} сохранённые метаданные
                </p>
                {isFile && o.native_metadata && (
                  <FileSummary
                    value={{ ...o.file_spec, ...o.native_metadata }}
                  />
                )}
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Поле</th>
                        <th>Общий тип</th>
                        <th>Native type</th>
                        <th>NULL</th>
                      </tr>
                    </thead>
                    <tbody>
                      {o.columns.map((c) => (
                        <tr key={c.name}>
                          <td>{c.name}</td>
                          <td>{c.data_type}</td>
                          <td>{c.native_type ?? c.data_type}</td>
                          <td>
                            {c.nullability_known === false
                              ? "неизвестно"
                              : String(c.nullable)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <details>
                  <summary>Ключи и ограничения</summary>
                  <pre className="connector-json">
                    {JSON.stringify(
                      {
                        unique_keys: (o.unique_keys ?? []).map((raw) => {
                          const key = raw as { columns?: string[] };
                          return {
                            ...key,
                            columns: key.columns?.map(
                              (id) =>
                                o.columns.find((column) => column.id === id)
                                  ?.name ?? id,
                            ),
                          };
                        }),
                        constraints: o.constraints ?? [],
                        checks: o.native_metadata?.checks ?? [],
                      },
                      null,
                      2,
                    )}
                  </pre>
                </details>
                <details>
                  <summary>Внешние ключи и связи</summary>
                  <ForeignKeys
                    value={
                      o.native_metadata?.foreign_keys ??
                      o.constraints?.filter(
                        (c) => (c as { type?: string }).type === "foreign_key",
                      )
                    }
                  />
                </details>
                <AnalyticalMetadata value={o.native_metadata ?? {}} />
                <details>
                  <summary>Native metadata и параметры типов</summary>
                  <pre className="connector-json">
                    {JSON.stringify(
                      {
                        native_metadata: o.native_metadata ?? {},
                        columns: o.columns.map((c) => ({
                          name: c.name,
                          native_type: c.native_type,
                          universal_type: c.universal_type,
                          identity: c.identity,
                          generated: c.generated,
                        })),
                      },
                      null,
                      2,
                    )}
                  </pre>
                </details>
              </article>
            ))(inspected)}
          {inspected && (
            <section
              className="connector-card"
              aria-label="Offline сравнение Dataset"
            >
              <h3>Сравнение сохранённых Dataset</h3>
              <p className="muted">
                Сравниваются только снимки Metadata Repository. Неподдерживаемые
                native свойства остаются неизвестными; внешние системы не
                запрашиваются.
              </p>
              <label>
                Подключение для сравнения
                <select
                  value={compareSource}
                  disabled={busy}
                  onChange={(e) => {
                    setCompareSource(e.target.value);
                    setCompareSnapshot("");
                    setCompareIndex(0);
                    setComparison(undefined);
                  }}
                >
                  <option value="">Выберите подключение</option>
                  {connections.data?.map((connection) => (
                    <option
                      key={connection.source_id}
                      value={connection.source_id}
                    >
                      {connection.name} · {connection.connector_id}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Снимок для сравнения
                <select
                  value={compareSnapshot}
                  disabled={busy}
                  onChange={(e) => {
                    setCompareSnapshot(e.target.value);
                    setCompareIndex(0);
                    setComparison(undefined);
                  }}
                >
                  <option value="">Выберите сохранённый снимок</option>
                  {compareHistory.data?.map((item) => (
                    <option key={item.id} value={item.id}>
                      {new Date(item.collected_at).toLocaleString()} ·{" "}
                      {item.completeness}
                    </option>
                  ))}
                </select>
              </label>
              {compareSaved.data && (
                <label>
                  Dataset для сравнения
                  <select
                    value={compareIndex}
                    disabled={busy}
                    onChange={(e) => {
                      setCompareIndex(Number(e.target.value));
                      setComparison(undefined);
                    }}
                  >
                    {compareSaved.data.payload.objects.map((object, index) => (
                      <option key={index} value={index}>
                        {nativeDatasetPath(object)} · {object.kind}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {(compareHistory.error ?? compareSaved.error) && (
                <ErrorBox error={compareHistory.error ?? compareSaved.error} />
              )}
              <button
                disabled={
                  busy ||
                  !compareSnapshot ||
                  !compareSaved.data?.payload.objects[compareIndex]
                }
                onClick={() => void compare()}
              >
                Сравнить Dataset offline
              </button>
              {comparison !== undefined && (
                <pre
                  className="connector-json"
                  aria-label="Результат offline сравнения"
                >
                  {JSON.stringify(comparison, null, 2)}
                </pre>
              )}
            </section>
          )}
        </>
      )}
    </section>
  );
}

function FileSummary({ value }: { value: Record<string, unknown> }) {
  const paths = Array.isArray(value.objects)
    ? value.objects
    : Array.isArray(value.files)
      ? value.files
      : [];
  return (
    <div>
      <p>
        Источник схемы · {String(value.schema_origin ?? "не указан")} · Файлов в
        снимке · {paths.length}
      </p>
      <details>
        <summary>Партиции и файлы</summary>
        <pre className="connector-json">
          {JSON.stringify(
            {
              options: value.options,
              pattern: value.pattern,
              selected_files: value.selected_files,
              max_rows_per_file: value.max_rows_per_file,
              partition_columns: value.partition_columns,
              partition_filters: value.partition_filters,
              partitions: value.partitions,
              files: paths,
            },
            null,
            2,
          )}
        </pre>
      </details>
    </div>
  );
}
