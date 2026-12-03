import type { Attribute, Expr } from "./types";
const functions = [
  "COALESCE",
  "NULLIF",
  "UPPER",
  "LOWER",
  "TRIM",
  "CONCAT",
  "SUBSTRING",
  "ROUND",
  "ABS",
  "LENGTH",
  "DATE_ADD_DAYS",
  "DATE_DIFF_DAYS",
  "EXTRACT_YEAR",
];
const defaults: Record<string, Expr> = {
  attribute: { kind: "attribute", id: "" },
  literal: { kind: "literal", data_type: "text", value: "" },
  binary: { kind: "binary", op: "=", left: null, right: null },
  unary: { kind: "unary", op: "is_null", arg: null },
  call: { kind: "call", name: "COALESCE", args: [null, null] },
  cast: { kind: "cast", to: "text", arg: null },
  case: { kind: "case", cases: [{ when: null, then: null }], else: null },
};
export function ExpressionEditor({
  value,
  onChange,
  attributes,
  depth = 0,
}: {
  value: Expr | null;
  onChange: (value: Expr | null) => void;
  attributes: Attribute[];
  depth?: number;
}) {
  const child = (v: Expr | null, change: (v: Expr | null) => void) => (
    <ExpressionEditor
      value={v}
      onChange={change}
      attributes={attributes}
      depth={depth + 1}
    />
  );
  return (
    <fieldset className="expression-editor">
      <legend>Выражение {depth > 0 ? depth : ""}</legend>
      <select
        aria-label="Вид выражения"
        value={value?.kind ?? ""}
        onChange={(e) =>
          onChange(
            e.target.value ? structuredClone(defaults[e.target.value]) : null,
          )
        }
      >
        <option value="">Выберите выражение</option>
        <option value="attribute">Атрибут</option>
        <option value="literal">Константа</option>
        {depth < 10 && (
          <>
            <option value="binary">Операция</option>
            <option value="unary">NULL / NOT</option>
            <option value="call">Функция</option>
            <option value="cast">Преобразование типа</option>
            <option value="case">CASE</option>
          </>
        )}
      </select>
      {value?.kind === "attribute" && (
        <select
          aria-label="Атрибут выражения"
          value={value.input ? `${value.input}|${value.id}` : value.id}
          onChange={(e) => {
            const a = attributes.find(
              (a) =>
                (a.input_port ? `${a.input_port}|${a.id}` : a.id) ===
                e.target.value,
            );
            onChange({
              ...value,
              id: a?.id ?? "",
              ...(a?.input_port ? { input: a.input_port } : {}),
            });
          }}
        >
          <option value="">Выберите атрибут</option>
          {attributes.map((a) => (
            <option
              key={`${a.input_port ?? "in"}|${a.id}`}
              value={a.input_port ? `${a.input_port}|${a.id}` : a.id}
            >
              {a.input_port ? `${a.input_port} · ` : ""}
              {a.name} · {a.data_type}
            </option>
          ))}
        </select>
      )}
      {value?.kind === "literal" && (
        <div className="pipeline-field-row">
          <label>
            Тип
            <input
              value={value.data_type}
              onChange={(e) =>
                onChange({ ...value, data_type: e.target.value })
              }
            />
          </label>
          <label>
            Значение
            <input
              value={value.value === null ? "" : String(value.value)}
              disabled={value.value === null}
              onChange={(e) =>
                onChange({
                  ...value,
                  value:
                    /^(integer|bigint|numeric|double precision|real|smallint)$/.test(
                      value.data_type,
                    ) && e.target.value !== ""
                      ? Number(e.target.value)
                      : value.data_type === "boolean"
                        ? e.target.value === "true"
                        : e.target.value,
                })
              }
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={value.value === null}
              onChange={(e) =>
                onChange({ ...value, value: e.target.checked ? null : "" })
              }
            />
            NULL
          </label>
        </div>
      )}
      {value?.kind === "binary" && (
        <>
          <select
            aria-label="Оператор"
            value={value.op}
            onChange={(e) => onChange({ ...value, op: e.target.value })}
          >
            {[
              "=",
              "!=",
              "<",
              "<=",
              ">",
              ">=",
              "+",
              "-",
              "*",
              "/",
              "and",
              "or",
            ].map((o) => (
              <option key={o}>{o}</option>
            ))}
          </select>
          {child(value.left, (v) => onChange({ ...value, left: v }))}
          {child(value.right, (v) => onChange({ ...value, right: v }))}
        </>
      )}
      {value?.kind === "unary" && (
        <>
          <select
            aria-label="Унарный оператор"
            value={value.op}
            onChange={(e) => onChange({ ...value, op: e.target.value })}
          >
            {["is_null", "is_not_null", "not", "neg"].map((o) => (
              <option key={o}>{o}</option>
            ))}
          </select>
          {child(value.arg, (v) => onChange({ ...value, arg: v }))}
        </>
      )}
      {value?.kind === "call" && (
        <>
          <select
            aria-label="Функция"
            value={value.name}
            onChange={(e) => onChange({ ...value, name: e.target.value })}
          >
            {functions.map((f) => (
              <option key={f}>{f}</option>
            ))}
          </select>
          {value.args.map((a, i) => (
            <div key={i}>
              {child(a, (v) =>
                onChange({
                  ...value,
                  args: value.args.map((old, j) => (j === i ? v : old)),
                }),
              )}
              <button
                onClick={() =>
                  onChange({
                    ...value,
                    args: value.args.filter((_, j) => j !== i),
                  })
                }
              >
                Удалить аргумент {i + 1}
              </button>
            </div>
          ))}
          <button
            onClick={() => onChange({ ...value, args: [...value.args, null] })}
          >
            Добавить аргумент
          </button>
        </>
      )}
      {value?.kind === "cast" && (
        <>
          <label>
            Целевой тип
            <input
              value={value.to}
              onChange={(e) => onChange({ ...value, to: e.target.value })}
            />
          </label>
          {child(value.arg, (v) => onChange({ ...value, arg: v }))}
          <small>Совместимость и риски проверяются сервером.</small>
        </>
      )}
      {value?.kind === "case" && (
        <>
          {value.cases.map((c, i) => (
            <div key={i}>
              <strong>WHEN</strong>
              {child(c.when, (v) =>
                onChange({
                  ...value,
                  cases: value.cases.map((old, j) =>
                    j === i ? { ...old, when: v } : old,
                  ),
                }),
              )}
              <strong>THEN</strong>
              {child(c.then, (v) =>
                onChange({
                  ...value,
                  cases: value.cases.map((old, j) =>
                    j === i ? { ...old, then: v } : old,
                  ),
                }),
              )}
            </div>
          ))}
          <button
            onClick={() =>
              onChange({
                ...value,
                cases: [...value.cases, { when: null, then: null }],
              })
            }
          >
            Добавить WHEN
          </button>
          <strong>ELSE</strong>
          {child(value.else, (v) => onChange({ ...value, else: v }))}
        </>
      )}
    </fieldset>
  );
}
