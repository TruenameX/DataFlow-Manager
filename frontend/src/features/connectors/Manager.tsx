import { useState, type FormEvent } from "react";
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
  supported_versions: string[];
  authentication_methods: string[];
  configuration_schema: Schema;
  authentication_schema: Schema;
  capabilities: Record<string, { supported: boolean; reason: string }>;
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
    name: string;
    data_type: string;
    native_type?: string;
    nullable: boolean;
  }[];
};
type Saved = { payload: { objects: Dataset[] } };
const base = "/api/v1";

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
  const [explorer, setExplorer] = useState<unknown>();
  const [prefix, setPrefix] = useState("");
  const [snapshot, setSnapshot] = useState("");
  const chosen = catalog.data?.find((c) => c.connector_id === type);
  const source = connections.data?.find((c) => c.source_id === active);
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
  async function action(operation: string, body?: unknown) {
    setBusy(true);
    setError(undefined);
    setNotice("");
    try {
      const result = await request<Record<string, unknown>>(
        `${base}/connections/${active}/${operation}`,
        "POST",
        body,
      );
      if (operation === "check")
        setNotice(
          result.status === "success"
            ? "Подключение установлено"
            : `Проверка: ${String(result.error_category)}`,
        );
      else setExplorer(result);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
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
      else if (prop.type === "integer") configuration[name] = Number(raw);
      else if (prop.type === "array")
        configuration[name] = raw.split("\n").map((p) => p.trim());
      else if (raw !== "") configuration[name] = raw;
    }
    const credentials: Record<string, string> = {};
    for (const name of Object.keys(chosen.authentication_schema.properties)) {
      const value = String(data.get("auth-" + name) ?? "");
      if (value) credentials[name] = value;
    }
    setBusy(true);
    setError(undefined);
    try {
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
      form.reset();
      setType("");
      setActive(result.source_id);
      setNotice(
        "Подключение сохранено. Запись запрещена до отдельного разрешения назначения.",
      );
      await cache.invalidateQueries({ queryKey: ["connections"] });
      await cache.invalidateQueries({ queryKey: ["sources"] });
    } catch (e) {
      setError(e);
    } finally {
      // Credentials never enter query cache/preferences/output; clear DOM fields.
      form
        .querySelectorAll<HTMLInputElement>('input[type="password"]')
        .forEach((input) => {
          input.value = "";
        });
      Object.keys(credentials).forEach((key) => {
        credentials[key] = "";
      });
      setBusy(false);
    }
  }
  async function collect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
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
      };
      const result = await request<{
        id?: string;
        status?: string;
        error_category?: string;
      }>(`${base}/connections/${active}/metadata`, "POST", body);
      if (result.id) {
        setSnapshot(result.id);
        await cache.invalidateQueries({
          queryKey: ["connection-snapshots", active],
        });
        setNotice("Неизменяемый снимок сохранён");
      } else setNotice(`Сбор: ${result.error_category ?? result.status}`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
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
                {c.limitations.map((l) => (
                  <p key={l}>{l}</p>
                ))}
              </details>
              <button
                disabled={!c.driver_available || busy}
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
      {chosen && (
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
                  TLS: проверка сертификата и имени сервера обязательна
                </p>
              ) : (
                <label key={name}>
                  {name}
                  {prop.enum ? (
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
                      type={prop.type === "integer" ? "number" : "text"}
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
          <label>
            Аутентификация
            <select value={auth} onChange={(e) => setAuth(e.target.value)}>
              {chosen.authentication_methods.map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          {Object.keys(chosen.authentication_schema.properties)
            .filter(
              (name) => name !== "session_token" || auth === "session_token",
            )
            .map((name) => (
              <label key={name}>
                {name}
                <input
                  name={"auth-" + name}
                  type="password"
                  required={chosen.authentication_schema.required?.includes(
                    name,
                  )}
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
          onChange={(e) => {
            setActive(e.target.value);
            setSnapshot("");
            setExplorer(undefined);
          }}
        >
          <option value="">Выберите подключение</option>
          {connections.data?.map((c) => (
            <option key={c.source_id} value={c.source_id}>
              {c.name} · {c.connector_id}
            </option>
          ))}
        </select>
      </label>
      {source && (
        <>
          <div className="toolbar">
            <button disabled={busy} onClick={() => void action("check")}>
              Проверить подключение
            </button>
            {source.connector_id !== "postgresql" && (
              <button disabled={busy} onClick={() => void action("discover")}>
                Обнаружить Dataset
              </button>
            )}
          </div>
          <p className="muted">
            Ревизия {source.revision} · Чтение{" "}
            {source.read_enabled ? "разрешено" : "запрещено"} · Write
            default-deny
          </p>
          {source.connector_id === "s3" && (
            <label>
              Разрешённый prefix
              <input
                value={prefix}
                onChange={(e) => setPrefix(e.target.value)}
              />
              <button
                disabled={busy}
                onClick={() =>
                  void action("discover", { prefix: prefix || undefined })
                }
              >
                Открыть prefix
              </button>
            </label>
          )}
          {explorer !== undefined && (
            <button
              disabled={busy || !(explorer as { cursor?: string }).cursor}
              onClick={() =>
                void action("discover", {
                  cursor: (explorer as { cursor?: string }).cursor,
                  ...(source.connector_id === "s3" && prefix ? { prefix } : {}),
                })
              }
            >
              Следующая страница Dataset
            </button>
          )}
          {explorer !== undefined && (
            <pre className="connector-json">
              {JSON.stringify(explorer, null, 2)}
            </pre>
          )}
          {source.connector_id !== "postgresql" && (
            <form className="connector-form" onSubmit={collect}>
              <h3>Явный сбор метаданных</h3>
              <label>
                Имя таблицы / object key / новый dataset prefix
                <input name="dataset" required />
              </label>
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
                  <label>Manifest key для набора файлов (необязательно)<input name="manifest" /></label>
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
              onChange={(e) => setSnapshot(e.target.value)}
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
          {saved.data?.payload.objects.map((o, i) => (
            <article key={i} className="connector-card">
              <h3>{o.path?.map((p) => p[1]).join(" / ") ?? o.name}</h3>
              <p>{o.kind} · сохранённые метаданные</p>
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
                        <td>{String(c.nullable)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </article>
          ))}
        </>
      )}
    </section>
  );
}
