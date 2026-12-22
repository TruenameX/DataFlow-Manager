import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "../../api/client";
import { ErrorBox } from "../../components/ui";
import type { Connection } from "./Manager";
import "./lakehouse.css";

type Table = {
  id: string;
  name: string;
  namespace: string;
  table_uuid: string;
  metadata: string;
  current: string | null;
  registered: string;
  refreshed: string;
  stale: boolean;
};
type FileItem = {
  path: string;
  identity: string;
  spec_id: number;
  rows: string;
  bytes: number;
};
type View = {
  pin: {
    snapshot: string | null;
    schema_id: number;
    plan_hash: string;
    bytes: number;
    files: number;
    table_uuid: string;
  };
  location: string;
  current: string | null;
  declared_rows: string;
  manifest_list: string | null;
  snapshots: {
    id: string;
    parent: string | null;
    time: number;
    sequence: string;
    operation: string | null;
    schema_id: number;
  }[];
  schemas: {
    id: number;
    fields: { id: number; name: string; type: string; required: boolean }[];
  }[];
  specs: {
    "spec-id": number;
    fields: { "source-id": number; name: string; transform: string }[];
  }[];
  manifests: {
    path: string;
    spec_id: number;
    added: number;
    existing: number;
    deleted: number;
  }[];
  active: FileItem[];
};
type ResponseData = View & {
  id?: string;
  status?: string;
  error_category?: string;
  rows?: Record<string, string | null>[];
};
const display = (v: unknown) => (v == null ? "UNKNOWN" : String(v));
const time = (v: string | number) => new Date(v).toISOString();
export function compareLake(a: View, b: View) {
  const before = new Map(a.active.map((f) => [f.path, f.identity]));
  const after = new Map(b.active.map((f) => [f.path, f.identity]));
  return Array.from(new Set([...before.keys(), ...after.keys()]))
    .sort()
    .map((path) => ({
      path,
      state: !before.has(path)
        ? "ADDED"
        : !after.has(path)
          ? "DELETED"
          : before.get(path) === after.get(path)
            ? "UNCHANGED"
            : "MODIFIED",
    }));
}
function schemaDelta(a: View, b: View) {
  const describe = (view: View) =>
    new Map(
      view.schemas
        .find((s) => s.id === view.pin.schema_id)
        ?.fields.map((f) => [
          f.id,
          [f.name, f.type, f.required ? "NOT NULL" : "NULL"].join(" "),
        ]),
    );
  const before = describe(a),
    after = describe(b);
  return [...new Set([...before.keys(), ...after.keys()])]
    .filter((id) => before.get(id) !== after.get(id))
    .map(
      (id) =>
        "#" +
        id +
        " · " +
        (before.get(id) ?? "—") +
        " → " +
        (after.get(id) ?? "—"),
    );
}
export function Lakehouse({
  source,
  onSaved,
}: {
  source: Connection;
  onSaved: (id: string) => void;
}) {
  const url = "/api/v1/connections/" + source.source_id + "/lakehouse";
  const client = useQueryClient();
  const catalog = useQuery({
    queryKey: ["lake", source.source_id, source.revision],
    queryFn: ({ signal }) =>
      request<{ tables: Table[]; driver: boolean }>(
        url,
        "GET",
        undefined,
        signal,
      ),
    retry: false,
  });
  const [query, filter] = useState(""),
    [page, move] = useState(0),
    [sort, order] = useState("name"),
    [fresh, setFresh] = useState(false);
  const [selected, select] = useState<Table>(),
    [view, show] = useState<View>(),
    [prior, compare] = useState<View>(),
    [preview, rows] = useState<ResponseData["rows"]>(),
    [saved, save] = useState("");
  const [busy, wait] = useState(false),
    [error, fail] = useState<unknown>(),
    [utc, at] = useState("");
  const list = (catalog.data?.tables ?? [])
    .filter(
      (t) =>
        (!fresh || !t.stale) &&
        [t.namespace, t.name, t.table_uuid, t.metadata]
          .join(" ")
          .toLowerCase()
          .includes(query.toLowerCase()),
    )
    .sort((a, b) =>
      sort === "name"
        ? a.name.localeCompare(b.name)
        : b.refreshed.localeCompare(a.refreshed),
    );
  async function run(
    action: string,
    params: Record<string, unknown>,
    table = selected,
    comparison = false,
  ) {
    if (busy) return;
    wait(true);
    fail(undefined);
    if (comparison) compare(undefined);
    if (action === "preview") rows(undefined);
    if (!comparison && (action === "inspect" || action === "register")) {
      show(undefined);
      compare(undefined);
      rows(undefined);
      save("");
      select(table);
    }
    try {
      const r = await request<ResponseData>(url, "POST", { action, ...params });
      if (r.status === "failed") {
        fail("Операция недоступна · " + r.error_category);
        return;
      }
      if (action === "register" || action === "save") {
        if (!r.id) throw Error();
        await Promise.all(
          ["lake", "connection-snapshots", "metadata-history"].map((k) =>
            client.invalidateQueries({ queryKey: [k] }),
          ),
        );
        if (action === "save") {
          save(r.id);
          onSaved(r.id);
        } else {
          filter("");
          setFresh(false);
          move(0);
          select(undefined);
        }
      } else if (r.pin.table_uuid !== table?.table_uuid) throw Error();
      else if (action === "preview") {
        if (r.pin.plan_hash !== view?.pin.plan_hash) throw Error();
        rows(r.rows);
      } else if (comparison) compare(r);
      else show(r);
    } catch (e) {
      fail(e);
    } finally {
      wait(false);
    }
  }
  const choose = (
    t: Table,
    snapshot?: string,
    utc?: string,
    comparison = false,
  ) => run("inspect", { registration: t.id, snapshot, utc }, t, comparison);
  const pinned = {
    registration: selected?.id,
    snapshot: view?.pin.snapshot ?? undefined,
    plan_hash: view?.pin.plan_hash,
  };
  const specs = (v: View) =>
    Array.from(new Set(v.manifests.map((m) => m.spec_id)))
      .sort()
      .join(", ") || "—";
  return (
    <section className="lake" aria-label="Lakehouse Explorer">
      <h3>Lakehouse · Apache Iceberg v2</h3>
      <p>
        Локальный каталог · Parquet · только чтение. Поддерживаются identity и
        таблицы без партиций. Снимки с удалениями строк и другие форматы
        недоступны.
      </p>
      {catalog.error && <ErrorBox error={catalog.error} />}
      {catalog.data && !catalog.data.driver && (
        <p role="alert">
          Установите опциональный пакет lakehouse в окружении приложения.
        </p>
      )}
      {typeof error === "string" ? (
        <p role="alert">{error}</p>
      ) : (
        error != null && <ErrorBox error={error} />
      )}
      <fieldset disabled={busy || !catalog.data?.driver}>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void run(
              "register",
              Object.fromEntries(new FormData(e.currentTarget)),
            );
          }}
        >
          <label>
            Пространство имён
            <input
              name="namespace"
              required
              maxLength={128}
              defaultValue="default"
            />
          </label>
          <label>
            Название таблицы
            <input required name="name" maxLength={128} />
          </label>
          <label>
            Путь к metadata JSON
            <input
              name="metadata"
              required
              placeholder="sales/metadata/00001.metadata.json"
              maxLength={1024}
            />
          </label>
          <button className="primary">Зарегистрировать или обновить</button>
        </form>
      </fieldset>
      <p>
        Для обновления укажите новый файл той же таблицы. Текущий снимок
        определяется по зарегистрированным метаданным.
      </p>
      <div className="actions">
        <input
          aria-label="Поиск таблиц"
          placeholder="Поиск по имени, UUID, пути"
          value={query}
          onChange={(e) => {
            filter(e.target.value);
            move(0);
          }}
        />
        <select
          aria-label="Сортировка таблиц"
          value={sort}
          onChange={(e) => {
            order(e.target.value);
            move(0);
          }}
        >
          <option value="name">По названию</option>
          <option value="date">По обновлению</option>
        </select>
        <label>
          <input
            type="checkbox"
            checked={fresh}
            onChange={(e) => {
              setFresh(e.target.checked);
              move(0);
            }}
          />{" "}
          Только актуальные привязки
        </label>
      </div>
      <fieldset disabled={busy}>
        <h4>Каталог таблиц · {list.length}</h4>
        {list.slice(page * 5, page * 5 + 5).map((t) => (
          <article key={t.id}>
            <button
              disabled={t.stale || !catalog.data?.driver}
              onClick={() => choose(t)}
            >
              {t.namespace}.{t.name}
            </button>{" "}
            ·{" "}
            {t.stale
              ? "Устарела"
              : selected?.id === t.id && view
                ? "Проверена при открытии"
                : "Доступность не проверена"}
            <div>
              {t.table_uuid} · {t.metadata}
            </div>
            <small>
              Снимок {t.current ?? "пусто"} · Регистрация {time(t.registered)} ·
              Обновление {time(t.refreshed)}
            </small>
          </article>
        ))}
        {list.length > 5 && (
          <div className="actions">
            <button disabled={!page} onClick={() => move(page - 1)}>
              Назад
            </button>
            {page + 1} / {Math.ceil(list.length / 5)}
            <button
              disabled={(page + 1) * 5 >= list.length}
              onClick={() => move(page + 1)}
            >
              Далее
            </button>
          </div>
        )}
        {busy && <p role="status">Проверка…</p>}
        {view && selected && (
          <>
            <h3>
              {selected.namespace}.{selected.name} · снимок{" "}
              {view.pin.snapshot ?? "пусто"}
            </h3>
            <p>
              {view.location} · Схема {view.pin.schema_id} · Спецификации{" "}
              {specs(view)} · Файлов {view.pin.files} ·{" "}
              {view.pin.bytes.toLocaleString("ru-RU")} Б · Строк по метаданным{" "}
              {display(view.declared_rows)}
            </p>
            <div className="actions">
              <button onClick={() => choose(selected)}>Текущий снимок</button>
              <label>
                Момент UTC
                <input
                  type="datetime-local"
                  step="0.001"
                  value={utc}
                  onChange={(e) => at(e.target.value)}
                />
              </label>
              <button
                disabled={!utc}
                onClick={() =>
                  choose(
                    selected,
                    undefined,
                    (utc.length === 16 ? utc + ":00" : utc) + "Z",
                  )
                }
              >
                Перейти по UTC
              </button>
            </div>
            <div className="actions">
              <button onClick={() => run("preview", pinned)}>Preview</button>
              <button className="primary" onClick={() => run("save", pinned)}>
                Сохранить снимок для Pipeline
              </button>
            </div>
            {saved && (
              <a
                href={
                  "/pipelines?" +
                  new URLSearchParams({
                    selection: saved,
                    source: source.source_id,
                  })
                }
              >
                Создать поток с этим Source
              </a>
            )}
            {preview && (
              <div className="lake-scroll">
                <table>
                  <caption>
                    Preview · {view.pin.snapshot ?? "пусто"} · до 20 строк
                  </caption>
                  <thead>
                    <tr>
                      {Object.keys(preview[0] ?? {}).map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {preview.map((r, i) => (
                      <tr key={i}>
                        {Object.entries(r).map(([k, v]) => (
                          <td key={k}>{v ?? "NULL"}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <h4>История снимков</h4>
            {view.snapshots.map((s) => (
              <article key={s.id}>
                <button
                  aria-pressed={s.id === view.pin.snapshot}
                  onClick={() => choose(selected, s.id)}
                >
                  {s.id}
                </button>{" "}
                · {time(s.time)} · {display(s.operation)} · Родитель{" "}
                {display(s.parent)} · Схема {s.schema_id} · № {s.sequence}{" "}
                <button
                  disabled={s.id === view.pin.snapshot}
                  onClick={() => choose(selected, s.id, undefined, true)}
                >
                  Сравнить с выбранным
                </button>
              </article>
            ))}
            {prior && (
              <article>
                <h4>
                  {prior.pin.snapshot} → {view.pin.snapshot}
                </h4>
                <p>
                  Схема {prior.pin.schema_id} → {view.pin.schema_id} ·
                  Спецификации {specs(prior)} → {specs(view)}
                </p>
                {schemaDelta(prior, view).map((row) => (
                  <div key={row}>{row}</div>
                ))}
                {compareLake(prior, view).map((f) => (
                  <div key={f.path}>
                    {f.state} · {f.path}
                  </div>
                ))}
              </article>
            )}
            <details open>
              <summary>Схемы и Field ID</summary>
              {view.schemas.map((s) => (
                <article key={s.id}>
                  <strong>
                    Schema ID {s.id}{" "}
                    {s.id === view.pin.schema_id ? "· выбрана" : ""}
                  </strong>
                  {s.fields.map((c) => (
                    <div key={c.id}>
                      #{c.id} · {c.name} · {c.type} ·{" "}
                      {c.required ? "NOT NULL" : "NULL"}
                    </div>
                  ))}
                </article>
              ))}
            </details>
            <details>
              <summary>Partition Specs</summary>
              {view.specs.map((s) => (
                <p key={s["spec-id"]}>
                  Spec ID {s["spec-id"]} ·{" "}
                  {s.fields
                    .map(
                      (f) =>
                        f.name +
                        " = " +
                        f.transform +
                        "(#" +
                        f["source-id"] +
                        ")",
                    )
                    .join(", ") || "без партиций"}
                </p>
              ))}
            </details>
            <details>
              <summary>Манифесты и активные файлы</summary>
              <p>{display(view.manifest_list)}</p>
              {view.manifests.map((m) => (
                <p key={m.path}>
                  {m.path} · Spec {m.spec_id} · +{m.added} / ={m.existing} / −
                  {m.deleted}
                </p>
              ))}
              {view.active.map((f) => (
                <p key={f.path}>
                  {f.path} · {f.bytes} Б · Заявлено строк {f.rows}
                </p>
              ))}
            </details>
          </>
        )}
      </fieldset>
    </section>
  );
}
