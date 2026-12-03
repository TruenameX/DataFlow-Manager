import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSources } from "../../api/queries";
import { Dialog, ErrorBox } from "../../components/ui";
import { useSession } from "../../stores/workspace";
import { metadataApi } from "./api";
interface Selection {
  source: string;
  snapshot: string;
  object: string;
}
export function Comparison({
  source,
  onClose,
}: {
  source: string;
  onClose: () => void;
}) {
  const [mode, setMode] = useState("snapshots");
  const [left, setLeft] = useState<Selection>({
    source,
    snapshot: "",
    object: "",
  });
  const [right, setRight] = useState<Selection>({
    source,
    snapshot: "",
    object: "",
  });
  const [result, setResult] =
    useState<Awaited<ReturnType<typeof metadataApi.compare>>>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [offset, setOffset] = useState(0);
  async function compare(next = 0) {
    setBusy(true);
    setError(undefined);
    try {
      const data = await metadataApi.compare({
        left: left.snapshot,
        right: right.snapshot,
        ...(mode === "objects"
          ? {
              left_object: Number(left.object),
              right_object: Number(right.object),
            }
          : {}),
        offset: next,
        limit: 100,
      });
      setResult(data);
      setOffset(next);
      useSession.getState().log("success", "Сравнение метаданных завершено");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title="Сравнение метаданных" onClose={onClose}>
      <p>
        Сравнение сохранённых каталогов. Отсутствие при ограниченных правах или
        другой области обозначается unknown. Переименования не угадываются,
        изменения не выполняются.
      </p>
      <label>
        Режим
        <select
          disabled={busy}
          value={mode}
          onChange={(e) => {
            setMode(e.target.value);
            setResult(undefined);
          }}
        >
          <option value="snapshots">Два снимка одного источника</option>
          <option value="objects">Два объекта, включая разные источники</option>
        </select>
      </label>
      <div className="metadata-comparison-selectors">
        <Selector
          disabled={busy}
          label="Левая сторона"
          value={left}
          onChange={(v) => {
            setLeft(v);
            setResult(undefined);
          }}
          objects={mode === "objects"}
        />
        <Selector
          disabled={busy}
          label="Правая сторона"
          value={right}
          onChange={(v) => {
            setRight(v);
            setResult(undefined);
          }}
          objects={mode === "objects"}
          fixedSource={mode === "snapshots" ? left.source : undefined}
        />
      </div>
      <div className="actions">
        <button
          className="primary"
          disabled={
            busy ||
            !left.snapshot ||
            !right.snapshot ||
            (mode === "snapshots" && left.source !== right.source) ||
            (mode === "objects" && (left.object === "" || right.object === ""))
          }
          onClick={() => void compare()}
        >
          Сравнить
        </button>
        <button onClick={onClose}>Закрыть</button>
      </div>
      {error != null && <ErrorBox error={error} />}
      {result && (
        <>
          <p role="status">
            Результатов: {result.total}.{" "}
            {result.counts &&
              Object.entries(result.counts)
                .map(([k, v]) => `${k}: ${v}`)
                .join(" · ")}
          </p>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Объект</th>
                  <th>Результат</th>
                  <th>Изменённые поля</th>
                </tr>
              </thead>
              <tbody>
                {result.items.map((row, i) => (
                  <tr key={i}>
                    <td>
                      {row.schema
                        ? row.schema + "." + row.name
                        : "Выбранные объекты"}
                    </td>
                    <td>
                      <span className="badge neutral">{row.status}</span>
                    </td>
                    <td>
                      {row.changed_fields.join(", ") || row.reason || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {result.total > 100 && (
            <div className="actions">
              <button
                disabled={busy || offset === 0}
                onClick={() => void compare(offset - 100)}
              >
                Назад
              </button>
              <button
                disabled={busy || offset + 100 >= result.total}
                onClick={() => void compare(offset + 100)}
              >
                Далее
              </button>
            </div>
          )}
        </>
      )}
    </Dialog>
  );
}
function Selector({
  disabled,
  label,
  value,
  onChange,
  objects,
  fixedSource,
}: {
  disabled: boolean;
  label: string;
  value: Selection;
  onChange: (v: Selection) => void;
  objects: boolean;
  fixedSource?: string;
}) {
  const sources = useSources();
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const source = fixedSource ?? value.source;
  const history = useQuery({
    queryKey: ["metadata", "history", source],
    queryFn: () => metadataApi.history(source),
    enabled: !!source,
    retry: false,
  });
  const rows = useQuery({
    queryKey: ["metadata", "selection", value.snapshot, search, offset],
    queryFn: () =>
      metadataApi.objects(value.snapshot, { search, offset, limit: 100 }),
    enabled: objects && !!value.snapshot,
    retry: false,
  });
  return (
    <fieldset disabled={disabled}>
      <legend>{label}</legend>
      <label>
        Источник
        <select
          aria-label="Источник"
          value={source}
          onChange={(e) =>
            onChange({ source: e.target.value, snapshot: "", object: "" })
          }
          disabled={fixedSource !== undefined}
        >
          <option value="">Выберите источник</option>
          {sources.data?.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Снимок
        <select
          aria-label="Снимок"
          value={value.source === source ? value.snapshot : ""}
          onChange={(e) =>
            onChange({ source, snapshot: e.target.value, object: "" })
          }
        >
          <option value="">Выберите снимок</option>
          {history.data?.map((s) => (
            <option key={s.id} value={s.id}>
              {new Date(s.collected_at).toLocaleString()} · {s.scope.join(", ")}{" "}
              · {s.id.slice(0, 8)}
            </option>
          ))}
        </select>
      </label>
      {history.isError && <ErrorBox error={history.error} />}
      {objects && (
        <>
          <label>
            Найти объект
            <input
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
            />
          </label>
          <label>
            Объект
            <select
              aria-label="Объект"
              value={value.object}
              onChange={(e) => onChange({ ...value, object: e.target.value })}
            >
              <option value="">Выберите объект</option>
              {rows.data?.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.schema}.{o.name} · {o.kind}
                </option>
              ))}
            </select>
          </label>
          <div className="actions">
            <button disabled={!offset} onClick={() => setOffset(offset - 100)}>
              Назад
            </button>
            <button
              disabled={rows.data?.length !== 100}
              onClick={() => setOffset(offset + 100)}
            >
              Далее
            </button>
          </div>
          {rows.isError && <ErrorBox error={rows.error} />}
        </>
      )}
    </fieldset>
  );
}
