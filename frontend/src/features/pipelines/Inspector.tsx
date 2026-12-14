import { isStorage } from "../connectors/storage";
import { useState } from "react";
import type { Attribute, Binding, Expr, GraphNode } from "./types";
import { id } from "./types";
import { BindingPicker } from "./BindingPicker";
import { ExpressionEditor } from "./Expression";
import { MappingVisual } from "./MappingVisual";
type Field = Record<string, unknown>;
const literal = (): Expr => ({ kind: "literal", data_type: "text", value: "" });
export function Inspector({
  node,
  attributes,
  output,
  onChange,
  onClose,
}: {
  node: GraphNode;
  attributes: Attribute[];
  output: Attribute[];
  onChange: (n: GraphNode) => void;
  onClose?: () => void;
}) {
  const c = node.config;
  const binding = (c.binding ?? null) as Binding | null;
  const fields = (c.fields ?? []) as Field[];
  const analytical = ["greenplum", "teradata", "vertica", "starrocks"].includes(
    binding?.connector_id ?? "",
  );
  const nativeUnique = Boolean(
    binding?.unique_keys.some((k) => k.validated && !k.deferrable),
  );
  const starRocksKey = Boolean(
    binding?.unique_keys.some(
      (k) =>
        k.validated &&
        !k.deferrable &&
        k.columns.length > 0 &&
        k.columns.every((id) => {
          const column = binding.columns.find((c) => c.id === id);
          return (
            column &&
            !column.nullable &&
            ["smallint", "integer", "bigint"].includes(column.data_type)
          );
        }),
    ),
  );
  const appendSupported =
    binding?.connector_id !== "starrocks" ||
    binding.storage_model === "DUP_KEYS";
  const upsertSupported =
    binding?.connector_id !== "clickhouse" &&
    !isStorage(binding?.connector_id) &&
    (!analytical || nativeUnique) &&
    (binding?.connector_id !== "greenplum" ||
      (binding.native_engine ?? binding.storage_model) === "heap") &&
    (binding?.connector_id !== "starrocks" ||
      (binding.storage_model === "PRIMARY_KEYS" && starRocksKey));
  const loadMethod =
    binding?.connector_id === "starrocks"
      ? "stream_load"
      : binding?.connector_id === "teradata" || c.mode === "upsert"
        ? "batch"
        : "copy";

  const [search, setSearch] = useState("");
  const [unmapped, setUnmapped] = useState(false);
  const [selected, setSelected] = useState<string>();
  const config = (patch: Record<string, unknown>) => {
    const next = { ...c, ...patch };
    if (
      !["greenplum", "teradata", "vertica", "starrocks"].includes(
        (next.binding as Binding | null)?.connector_id ?? "",
      )
    )
      delete next.load_method;
    onChange({ ...node, config: next });
  };
  const update = (i: number, patch: Field) =>
    config({
      fields: fields.map((f, j) => (i === j ? { ...f, ...patch } : f)),
    });
  const remove = (i: number) =>
    config({ fields: fields.filter((_, j) => i !== j) });
  const attr = (value: unknown, change: (s: string) => void, port?: string) => (
    <select
      aria-label="Входной атрибут"
      value={String(value ?? "")}
      onChange={(e) => change(e.target.value)}
    >
      <option value="">Выберите атрибут</option>
      {attributes
        .filter((a) => !port || a.input_port === port)
        .map((a) => (
          <option key={a.id} value={a.id}>
            {a.input_port ? `${a.input_port} · ` : ""}
            {a.name} · {a.data_type}
          </option>
        ))}
    </select>
  );
  const checkList = (
    values: string[],
    change: (v: string[]) => void,
    attrs = attributes,
  ) => (
    <div className="attribute-checklist">
      {attrs.map((a) => (
        <label key={a.id}>
          <input
            type="checkbox"
            checked={values.includes(a.id)}
            onChange={(e) =>
              change(
                e.target.checked
                  ? [...values, a.id]
                  : values.filter((v) => v !== a.id),
              )
            }
          />
          {a.name}
          <small>
            {a.data_type}
            {a.nullable ? " · NULL" : ""}
          </small>
        </label>
      ))}
    </div>
  );
  const expression = (v: unknown, change: (v: Expr | null) => void) => (
    <ExpressionEditor
      value={(v ?? null) as Expr | null}
      onChange={change}
      attributes={attributes}
    />
  );
  return (
    <div className="pipeline-inspector-content">
      <h2>
        {node.type}
        {onClose && (
          <button aria-label="Закрыть Inspector" onClick={onClose}>
            ×
          </button>
        )}
      </h2>
      <label>
        Название узла
        <input
          value={node.label}
          maxLength={200}
          onChange={(e) => onChange({ ...node, label: e.target.value })}
        />
      </label>
      {["Source", "Mapping", "Target"].includes(node.type) && (
        <BindingPicker
          binding={binding}
          target={node.type !== "Source"}
          onChange={(b) =>
            config({
              binding: b,
              ...(node.type === "Source"
                ? { columns: b.columns.map((a) => a.id) }
                : node.type === "Target"
                  ? {
                      mode: null,
                      conflict_keys: [],
                      update_columns: [],
                      load_method: null,
                    }
                  : {}),
            })
          }
        />
      )}
      {node.type === "Source" && binding && (
        <>
          <h3>Входные атрибуты</h3>
          {checkList(
            (c.columns ?? []) as string[],
            (v) => config({ columns: v }),
            binding.columns,
          )}
        </>
      )}
      {node.type === "Filter" &&
        expression(c.condition, (v) => config({ condition: v }))}
      {node.type === "Join" && (
        <>
          <label>
            Соединение
            <select
              value={String(c.join_type ?? "inner")}
              onChange={(e) => config({ join_type: e.target.value })}
            >
              {["inner", "left", "right", "full"].map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </label>
          <p>
            Левый и правый входы обозначены на canvas. Используйте AND для
            составных условий.
          </p>
          {expression(c.condition, (v) => config({ condition: v }))}
        </>
      )}
      {node.type === "Distinct" && (
        <p>
          Удаление полностью совпадающих выходных строк. Порядок не
          гарантируется.
        </p>
      )}
      {binding?.connector_id === "teradata" && (
        <p role="alert">
          Teradata недоступна для ETL. Выберите другое подключение.
        </p>
      )}
      {node.type === "Target" &&
        binding &&
        binding.connector_id !== "teradata" && (
          <>
            <label>
              Режим загрузки
              <select
                aria-label="Режим загрузки"
                value={String(c.mode ?? "")}
                onChange={(e) =>
                  config(
                    analytical
                      ? { mode: e.target.value || null, load_method: null }
                      : { mode: e.target.value || null },
                  )
                }
              >
                <option value="">Выберите явно</option>
                {isStorage(binding?.connector_id) ? (
                  <option value="create">Создать новые объекты</option>
                ) : appendSupported ? (
                  <option value="append">Append</option>
                ) : null}
                {upsertSupported && <option value="upsert">Upsert</option>}
              </select>
            </label>
            {isStorage(binding.connector_id) && (
              <p className="muted">
                Назначение · {binding.format?.toUpperCase()} · только создание.
                Размер пакета ограничен профилем запуска. Параметры публикации
                закреплены в снимке.
              </p>
            )}
            {analytical && (
              <>
                <label>
                  Механизм загрузки
                  <select
                    aria-label="Механизм загрузки"
                    value={String(c.load_method ?? loadMethod)}
                    onChange={(e) => config({ load_method: e.target.value })}
                  >
                    <option value={loadMethod}>
                      {loadMethod === "copy"
                        ? "COPY · native transaction"
                        : loadMethod === "stream_load"
                          ? "Stream Load · публикация каждой загрузки"
                          : "Пакетная запись"}
                    </option>
                  </select>
                </label>
                <p className="muted">
                  Размер пакета и лимит байтов задаются в ресурсном профиле
                  запуска. Состояние публикации и отклонённые строки
                  отображаются по ответу сервера.
                </p>
              </>
            )}
            {binding.connector_id === "starrocks" && (
              <p className="muted">
                Append доступен для Duplicate Key; Upsert — для Primary Key с
                целочисленным ключом до 64 бит без NULL. Upsert заменяет всю
                строку: требуется передать все записываемые столбцы и выбрать
                все неключевые столбцы для обновления. Частичное обновление не
                поддерживается.
              </p>
            )}
            {c.mode === "upsert" && (
              <>
                <h3>Атрибуты конфликта</h3>
                {checkList(
                  (c.conflict_keys ?? []) as string[],
                  (v) => config({ conflict_keys: v }),
                  binding.columns,
                )}
                <h3>Обновляемые атрибуты</h3>
                {checkList(
                  (c.update_columns ?? []) as string[],
                  (v) => config({ update_columns: v }),
                  binding.columns,
                )}
              </>
            )}
            <p>Декларативная спецификация. Данные не записываются.</p>
          </>
        )}
      {node.type === "Aggregate" && (
        <>
          <h3>GROUP BY</h3>
          {checkList((c.group_by ?? []) as string[], (v) =>
            config({ group_by: v }),
          )}
          <h3>Агрегаты</h3>
          {((c.aggregates ?? []) as Field[]).map((f, i) => (
            <fieldset key={String(f.id)}>
              <label>
                Имя
                <input
                  value={String(f.name ?? "")}
                  onChange={(e) =>
                    config({
                      aggregates: ((c.aggregates ?? []) as Field[]).map(
                        (old, j) =>
                          j === i ? { ...old, name: e.target.value } : old,
                      ),
                    })
                  }
                />
              </label>
              <select
                aria-label="Агрегатная функция"
                value={String(f.function)}
                onChange={(e) =>
                  config({
                    aggregates: ((c.aggregates ?? []) as Field[]).map(
                      (old, j) =>
                        j === i ? { ...old, function: e.target.value } : old,
                    ),
                  })
                }
              >
                {["count", "sum", "avg", "min", "max"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
              {attr(f.attribute, (v) =>
                config({
                  aggregates: ((c.aggregates ?? []) as Field[]).map((old, j) =>
                    j === i ? { ...old, attribute: v || null } : old,
                  ),
                }),
              )}
              <button
                onClick={() =>
                  config({
                    aggregates: ((c.aggregates ?? []) as Field[]).filter(
                      (_, j) => j !== i,
                    ),
                  })
                }
              >
                Удалить агрегат
              </button>
            </fieldset>
          ))}
          <button
            onClick={() =>
              config({
                aggregates: [
                  ...((c.aggregates ?? []) as Field[]),
                  { id: id(), name: "count", function: "count" },
                ],
              })
            }
          >
            Добавить агрегат
          </button>
        </>
      )}
      {node.type === "Union" && (
        <label>
          Семантика
          <select
            value={String(c.mode ?? "all")}
            onChange={(e) => config({ mode: e.target.value })}
          >
            <option value="all">UNION ALL</option>
            <option value="distinct">UNION DISTINCT</option>
          </select>
        </label>
      )}
      {node.type === "Mapping" && binding && (
        <>
          <h3>Attribute Mapping</h3>
          <div className="actions">
            <button
              onClick={() =>
                config({
                  fields: binding.columns.flatMap((t) => {
                    const matches = attributes.filter((a) => a.name === t.name);
                    return matches.length === 1
                      ? [
                          {
                            target: t.id,
                            expression: {
                              kind: "attribute",
                              id: matches[0].id,
                            },
                          },
                        ]
                      : [];
                  }),
                })
              }
            >
              Сопоставить по имени
            </button>
            <button onClick={() => config({ fields: [] })}>
              Очистить связи
            </button>
          </div>
          <label>
            Поиск атрибутов
            <input value={search} onChange={(e) => setSearch(e.target.value)} />
          </label>
          <label>
            <input
              type="checkbox"
              checked={unmapped}
              onChange={(e) => setUnmapped(e.target.checked)}
            />
            Только несопоставленные
          </label>
          <MappingVisual
            attributes={attributes.filter(
              (a) => !search || a.name.includes(search),
            )}
            targets={binding.columns.filter(
              (t) =>
                (!search || t.name.includes(search)) &&
                (!unmapped || !fields.some((f) => f.target === t.id)),
            )}
            fields={fields}
            selected={selected}
            onSelect={setSelected}
            onMap={(target, input) =>
              config({
                fields: [
                  ...fields.filter((f) => f.target !== target),
                  { target, expression: { kind: "attribute", id: input } },
                ],
              })
            }
          />
          <p>
            Выберите входной, затем целевой атрибут. На экране показано до 30
            входных атрибутов; полный список доступен ниже.
          </p>
          <div className="mapping-table">
            {binding.columns
              .filter(
                (t) =>
                  (!search || t.name.includes(search)) &&
                  (!unmapped || !fields.some((f) => f.target === t.id)),
              )
              .map((t) => {
                const f = fields.find((f) => f.target === t.id);
                const change = (v: Expr | null) =>
                  config({
                    fields: [
                      ...fields.filter((f) => f.target !== t.id),
                      ...(v ? [{ target: t.id, expression: v }] : []),
                    ],
                  });
                return (
                  <fieldset key={t.id}>
                    <legend>
                      {t.name} · {t.data_type}
                      {!t.nullable ? " · NOT NULL" : ""}
                      {t.generated ? " · generated" : ""}
                    </legend>
                    {expression(f?.expression, change)}
                    {f && (
                      <button onClick={() => change(null)}>
                        Удалить связь
                      </button>
                    )}
                  </fieldset>
                );
              })}
          </div>
        </>
      )}
      {["Select", "Transform", "Cast", "Constant", "Union", "Sort"].includes(
        node.type,
      ) && (
        <>
          <h3>Атрибуты / правила</h3>
          {fields.map((f, i) => (
            <fieldset key={String(f.id ?? i)}>
              <legend>{i + 1}</legend>
              {["Select", "Cast", "Sort"].includes(node.type) &&
                attr(f.attribute, (v) => update(i, { attribute: v }))}
              {["Select", "Transform", "Constant", "Union", "Cast"].includes(
                node.type,
              ) && (
                <label>
                  Выходное имя
                  <input
                    value={String(f.name ?? "")}
                    onChange={(e) => update(i, { name: e.target.value })}
                  />
                </label>
              )}
              {node.type === "Transform" && (
                <>
                  {expression(f.expression, (v) =>
                    update(i, { expression: v }),
                  )}
                  <label>
                    Заменить атрибут (необязательно)
                    {attr(f.replace, (v) => update(i, { replace: v || null }))}
                  </label>
                </>
              )}
              {node.type === "Cast" && (
                <label>
                  Целевой тип
                  <input
                    value={String(f.to ?? "text")}
                    onChange={(e) => update(i, { to: e.target.value })}
                  />
                </label>
              )}
              {node.type === "Constant" &&
                expression(
                  {
                    kind: "literal",
                    data_type: f.data_type ?? "text",
                    value: f.value ?? "",
                  },
                  (v) =>
                    v?.kind === "literal" &&
                    update(i, { data_type: v.data_type, value: v.value }),
                )}
              {node.type === "Union" && (
                <>
                  <label>
                    Левый вход
                    {attr(f.left, (v) => update(i, { left: v }), "left")}
                  </label>
                  <label>
                    Правый вход
                    {attr(f.right, (v) => update(i, { right: v }), "right")}
                  </label>
                </>
              )}
              {node.type === "Sort" && (
                <>
                  <select
                    aria-label="Направление"
                    value={String(f.direction ?? "asc")}
                    onChange={(e) => update(i, { direction: e.target.value })}
                  >
                    <option value="asc">ASC</option>
                    <option value="desc">DESC</option>
                  </select>
                  <select
                    aria-label="Порядок NULL"
                    value={String(f.nulls ?? "last")}
                    onChange={(e) => update(i, { nulls: e.target.value })}
                  >
                    <option value="first">NULLS FIRST</option>
                    <option value="last">NULLS LAST</option>
                  </select>
                </>
              )}
              <button onClick={() => remove(i)}>Удалить правило</button>
            </fieldset>
          ))}
          <button
            onClick={() =>
              config({
                fields: [
                  ...fields,
                  node.type === "Transform"
                    ? { id: id(), name: "calculated", expression: literal() }
                    : node.type === "Constant"
                      ? {
                          id: id(),
                          name: "constant",
                          data_type: "text",
                          value: "",
                        }
                      : node.type === "Union"
                        ? { id: id(), name: "column", left: "", right: "" }
                        : node.type === "Sort"
                          ? { attribute: "", direction: "asc", nulls: "last" }
                          : node.type === "Cast"
                            ? { attribute: "", to: "text" }
                            : { attribute: "", name: "" },
                ],
              })
            }
          >
            Добавить правило
          </button>
          {node.type === "Select" && (
            <button
              onClick={() =>
                config({
                  fields: attributes.map((a) => ({
                    attribute: a.id,
                    name: a.name,
                  })),
                })
              }
            >
              Выбрать все
            </button>
          )}
        </>
      )}
      <h3>Выходная структура</h3>
      {output.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Атрибут</th>
                <th>Тип</th>
                <th>NULL</th>
              </tr>
            </thead>
            <tbody>
              {output.map((a) => (
                <tr key={a.id}>
                  <td>{a.name}</td>
                  <td>{a.data_type}</td>
                  <td>{a.nullable ? "Да" : "Нет"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>Заполните конфигурацию и входы. Структура вычисляется backend.</p>
      )}
    </div>
  );
}
