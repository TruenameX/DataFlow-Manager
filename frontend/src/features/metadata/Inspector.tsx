import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ErrorBox } from "../../components/ui";
import { useSession } from "../../stores/workspace";
import { metadataApi } from "./api";
import { useMetadata, type MetadataTab } from "./store";
const sections = [
  "Overview",
  "Columns",
  "Keys",
  "Constraints",
  "Indexes",
  "Relationships",
  "Definition / DDL",
];
export function Inspector({ tab }: { tab: MetadataTab }) {
  const query = useQuery({
    queryKey: ["metadata", "object", tab.snapshot, tab.index],
    queryFn: () => metadataApi.object(tab.snapshot, tab.index),
    retry: false,
  });
  const [section, setSection] = useState("Overview");
  const [page, setPage] = useState(0);
  const [message, setMessage] = useState("");
  const [copied, setCopied] = useState(false);
  const definition = useQuery({
    queryKey: ["metadata", "ddl", tab.snapshot, tab.index],
    queryFn: () => metadataApi.ddl(tab.snapshot, tab.index),
    enabled: section === "Definition / DDL",
    retry: false,
  });
  const ui = useMetadata();
  if (query.isPending) return <p>Загрузка объекта из снимка…</p>;
  if (query.isError) return <ErrorBox error={query.error} />;
  const obj = query.data;
  async function relationship(schema: string, name: string) {
    setMessage("");
    try {
      const values = await metadataApi.objects(tab.snapshot, {
        schema,
        name,
        limit: 2,
      });
      const found = values.find(
        (o) =>
          o.name === name && ["table", "partitioned_table"].includes(o.kind),
      );
      if (found)
        ui.open({
          source: tab.source,
          snapshot: tab.snapshot,
          index: found.id,
          name: found.name,
        });
      else
        setMessage(
          "Связанный объект не входит в область снимка или недоступен.",
        );
    } catch {
      setMessage("Не удалось открыть связанный объект.");
    }
  }
  return (
    <article className="metadata-inspector">
      <div className="page-heading">
        <div>
          <h2>{obj.name}</h2>
          <p className="mono muted">
            {obj.schema}.{obj.name} · {obj.kind}
          </p>
        </div>
      </div>
      <div className="detail-tabs" role="tablist" aria-label="Разделы объекта">
        {sections.map((s) => (
          <button
            key={s}
            role="tab"
            aria-selected={section === s}
            className={section === s ? "active" : ""}
            onClick={() => {
              setSection(s);
              setPage(0);
            }}
          >
            {s}
          </button>
        ))}
      </div>
      {section === "Overview" && (
        <>
          <dl className="metadata-overview">
            <dt>Полный путь</dt>
            <dd className="mono">
              {obj.schema}.{obj.name}
            </dd>
            <dt>Тип</dt>
            <dd>{obj.kind}</dd>
            <dt>Комментарий</dt>
            <dd className="preserve-text">
              {obj.comment || "Не задан / недоступен"}
            </dd>
            <dt>Полнота</dt>
            <dd>
              Только доступные каталоги. Ограничения прав могут скрывать объекты
              и атрибуты.
            </dd>
          </dl>
          {obj.sequence && <pre>{JSON.stringify(obj.sequence, null, 2)}</pre>}
          {obj.category && (
            <dl>
              <dt>Категория пользовательского типа</dt>
              <dd>{obj.category}</dd>
              <dt>Базовый тип</dt>
              <dd>{obj.base_type || "—"}</dd>
              <dt>Enum</dt>
              <dd>{obj.enum_labels?.join(", ") || "—"}</dd>
            </dl>
          )}
        </>
      )}
      {section === "Columns" && (
        <>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "#",
                    "Атрибут",
                    "Тип данных",
                    "Nullable",
                    "Ключ",
                    "Default / Generated",
                    "Комментарий",
                  ].map((s) => (
                    <th key={s}>{s}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {obj.columns?.slice(page * 100, (page + 1) * 100).map((c) => (
                  <tr key={c.ordinal}>
                    <td>{c.ordinal}</td>
                    <td className="mono">{c.name}</td>
                    <td className="mono">{c.data_type}</td>
                    <td>{c.nullable ? "Да" : "Нет"}</td>
                    <td>
                      {obj.constraints
                        ?.filter(
                          (k) =>
                            ["p", "f", "u"].includes(k.type) &&
                            k.column_names.includes(c.name),
                        )
                        .map((k) => k.type.toUpperCase())
                        .join(", ") || "—"}
                    </td>
                    <td className="mono preserve-text">
                      {c.identity
                        ? "IDENTITY " + c.identity
                        : c.generated
                          ? "GENERATED " + c.generated + " " + (c.default ?? "")
                          : (c.default ?? "—")}
                    </td>
                    <td className="preserve-text">{c.comment || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!obj.columns?.length && <p>Атрибуты отсутствуют или недоступны.</p>}
          <Pagination
            page={page}
            count={obj.columns?.length ?? 0}
            setPage={setPage}
          />
        </>
      )}
      {["Keys", "Constraints"].includes(section) && (
        <Rows
          rows={(obj.constraints ?? []).filter(
            (c) => section !== "Keys" || ["p", "f", "u"].includes(c.type),
          )}
          fields={[
            "name",
            "type",
            "column_names",
            "referenced_schema",
            "referenced_table",
            "referenced_column_names",
            "definition",
            "validated",
            "deferrable",
          ]}
        />
      )}
      {section === "Indexes" && (
        <Rows
          rows={obj.indexes ?? []}
          fields={["name", "unique", "primary", "valid", "definition"]}
        />
      )}
      {section === "Relationships" && (
        <>
          <p className="muted">
            Непосредственные внешние ключи этого объекта. Переход использует
            сохранённый снимок.
          </p>
          {(obj.constraints ?? [])
            .filter((c) => c.type === "f")
            .map((c) => (
              <div className="relationship" key={c.name}>
                <strong>{c.name}</strong>
                <span>
                  {c.column_names.join(", ")} → {c.referenced_schema}.
                  {c.referenced_table} ({c.referenced_column_names?.join(", ")})
                </span>
                <button
                  onClick={() =>
                    void relationship(c.referenced_schema!, c.referenced_table!)
                  }
                >
                  Открыть связанный объект
                </button>
              </div>
            ))}
          {!(obj.constraints ?? []).some((c) => c.type === "f") && (
            <p>Доступных исходящих FK нет.</p>
          )}
          {message && <p role="status">{message}</p>}
        </>
      )}
      {section === "Definition / DDL" && (
        <>
          <p className="warning">
            Сгенерированная неполная реконструкция из каталогов, не исходный
            CREATE script. Определения и комментарии могут быть конфиденциальны.
            Только просмотр и копирование.
          </p>
          {definition.isError ? (
            <ErrorBox error={definition.error} />
          ) : definition.isPending ? (
            <p>Загрузка определения…</p>
          ) : (
            <>
              <button
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(definition.data.text);
                    setCopied(true);
                    useSession
                      .getState()
                      .log("info", "Определение объекта скопировано");
                  } catch {
                    setMessage(
                      "Браузер запретил копирование. Выделите текст вручную.",
                    );
                  }
                }}
              >
                {copied ? "Скопировано" : "Копировать DDL"}
              </button>
              <pre tabIndex={0}>{definition.data.text}</pre>
              {message && <p role="status">{message}</p>}
            </>
          )}
        </>
      )}
    </article>
  );
}
function Pagination({
  page,
  count,
  setPage,
}: {
  page: number;
  count: number;
  setPage: (page: number) => void;
}) {
  return count > 100 ? (
    <div className="actions">
      <button disabled={!page} onClick={() => setPage(page - 1)}>
        Назад
      </button>
      <span>
        {page * 100 + 1}–{Math.min((page + 1) * 100, count)} / {count}
      </span>
      <button
        disabled={(page + 1) * 100 >= count}
        onClick={() => setPage(page + 1)}
      >
        Далее
      </button>
    </div>
  ) : null;
}
function Rows({ rows, fields }: { rows: object[]; fields: string[] }) {
  const [page, setPage] = useState(0);
  return rows.length ? (
    <>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              {fields.map((f) => (
                <th key={f}>{f}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(page * 100, (page + 1) * 100).map((row, i) => (
              <tr key={i}>
                {fields.map((f) => (
                  <td className="preserve-text mono" key={f}>
                    {render((row as Record<string, unknown>)[f])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pagination page={page} count={rows.length} setPage={setPage} />
    </>
  ) : (
    <p>Сведения отсутствуют или недоступны.</p>
  );
}
function render(value: unknown) {
  return value == null
    ? "—"
    : Array.isArray(value)
      ? value.join(", ")
      : String(value);
}
