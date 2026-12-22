import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Folder, ChevronRight } from "lucide-react";
import { request } from "../../api/client";
import { ErrorBox } from "../../components/ui";
import type { Connection } from "./Manager";
import "./partitions.css";

type Status = "ADDED" | "MODIFIED" | "DELETED" | "UNCHANGED" | "UNKNOWN";
type PartKey = { name: string; value: string | null };
type FileInfo = { size: number; file_id: string | null; mtime: number | null };
type Partition = {
  id: string;
  keys: PartKey[];
  file_count: number;
  bytes: number;
  selectable: boolean;
  status: Status | null;
  files: {
    path: string;
    status: Status | null;
    properties_changed?: boolean;
    before: FileInfo | null;
    after: FileInfo | null;
  }[];
};
type Columns = {
  name: string;
  data_type: string;
  native_type?: string;
  nullable: boolean;
}[];
type Catalog = {
  snapshot_id: string;
  source_id: string;
  object_index: number;
  scope: string;
  inventory_complete: boolean;
  collected_at: string;
  completeness: string;
  format: string;
  stale: boolean;
  schema_status: "SAME" | "CHANGED" | "UNKNOWN" | null;
  columns: Columns;
  previous_columns: Columns | null;
  partitions: Partition[];
};
type Props = { source: Connection; onSaved: (id: string) => void };
type Snapshot = { id: string; collected_at: string; completeness: string };
const endpoint = "/api/v1/connector-snapshots/";
const statuses: Record<Status, string> = {
  ADDED: "Добавлены",
  MODIFIED: "Изменены",
  DELETED: "Удалены",
  UNCHANGED: "Без изменений",
  UNKNOWN: "Недостаточно данных",
};
const segment = (key: PartKey) =>
  key.name + "=" + (key.value === null ? "NULL" : JSON.stringify(key.value));
const label = (p: Partition) =>
  p.keys.map(segment).join(" / ") || "Без партиций";
const bytes = (value: number) => value.toLocaleString("ru-RU") + " Б";
const totals = (rows: Partition[]) => ({
  files: rows.reduce((n, r) => n + r.file_count, 0),
  bytes: bytes(rows.reduce((n, r) => n + r.bytes, 0)),
});
const pageSize = 20;

export function PartitionCatalog({ source, onSaved }: Props) {
  const [snapshot, setSnapshot] = useState("");
  const [before, setBefore] = useState("");
  const [saving, setSaving] = useState(false);
  const snapshots = useQuery({
    queryKey: ["connection-snapshots", source.source_id],
    queryFn: ({ signal }) =>
      request<Snapshot[]>(
        "/api/v1/connections/" +
          encodeURIComponent(source.source_id) +
          "/snapshots",
        "GET",
        undefined,
        signal,
      ),
    retry: false,
  });
  const catalog = useQuery({
    queryKey: [
      "partition-catalog",
      source.source_id,
      source.revision,
      snapshot,
      before,
    ],
    enabled: !!snapshot,
    queryFn: async ({ signal }) => {
      const result = await request<Catalog>(
        endpoint + "partitions",
        "POST",
        {
          snapshot_id: snapshot,
          object_index: 0,
          compare_to: before || undefined,
        },
        signal,
      );
      if (
        result.snapshot_id !== snapshot ||
        result.source_id !== source.source_id ||
        result.object_index !== 0
      )
        throw Error();
      return result;
    },
    retry: false,
  });
  // The snapshots API returns newest first. Only older snapshots are comparison baselines.
  const history = snapshots.data ?? [];
  const selectedIndex = history.findIndex((item) => item.id === snapshot);
  const options = (previous: boolean) =>
    (previous
      ? selectedIndex < 0
        ? []
        : history.slice(selectedIndex + 1)
      : history
    ).map((s) => (
      <option key={s.id} value={s.id}>
        {new Date(s.collected_at).toLocaleString("ru-RU")} · {s.id.slice(0, 8)}{" "}
        · {s.completeness}
      </option>
    ));
  return (
    <section className="partitions" aria-label="Каталог партиций HDFS">
      <h3>Партиции HDFS · {source.name}</h3>
      <p className="muted">
        Только сохранённые метаданные Dataset. Каталог не обращается к HDFS и не
        читает строки.
      </p>
      <div className="part-grid">
        <label>
          Текущий снимок
          <select
            disabled={saving}
            value={snapshot}
            onChange={(e) => {
              setSnapshot(e.target.value);
              setBefore("");
            }}
          >
            <option value="">Выберите снимок источника</option>
            {options(false)}
          </select>
        </label>
        <label>
          Сравнить с предыдущим снимком
          <select
            disabled={!snapshot || saving}
            value={before}
            onChange={(e) => setBefore(e.target.value)}
          >
            <option value="">Без сравнения</option>
            {options(true)}
          </select>
        </label>
      </div>
      {snapshots.data?.length === 0 && (
        <p>Для начала сохраните снимок Dataset на вкладке «Файлы».</p>
      )}
      {snapshots.error && <ErrorBox error={snapshots.error} />}
      {(snapshots.isLoading || catalog.isLoading) && (
        <p role="status">Загрузка метаданных…</p>
      )}
      {catalog.error ? (
        <>
          <ErrorBox error={catalog.error} />
          <p>
            {before
              ? "Проверьте совместимость источника, корня и области снимков."
              : "Выберите снимок входного Dataset с файлами HDFS."}
          </p>
        </>
      ) : (
        catalog.data && (
          <CatalogView
            key={JSON.stringify([snapshot, before])}
            data={catalog.data}
            compare={!!before}
            saving={saving}
            setSaving={setSaving}
            onSaved={onSaved}
          />
        )
      )}
    </section>
  );
}

function Schema({ columns }: { columns: Columns }) {
  return (
    <ul>
      {columns.map((c) => (
        <li key={c.name}>
          {c.name} · {c.data_type}
          {c.native_type &&
            c.native_type !== c.data_type &&
            ` · HDFS: ${c.native_type}`}
          {c.nullable ? " · допускает NULL" : ""}
        </li>
      ))}
    </ul>
  );
}
function FileMeta({ info }: { info: FileInfo | null }) {
  if (!info) return <>—</>;
  return (
    <>
      {bytes(info.size)} · ID {info.file_id ?? "—"} · mtime {info.mtime ?? "—"}
    </>
  );
}
function FileDetails({ row, compare }: { row: Partition; compare: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Файлы ({row.files.length})</summary>
      {open &&
        row.files.map((file) => (
          <div key={file.path} className="part-file">
            <bdi>{file.path}</bdi>{" "}
            {file.status && <strong>{file.status}</strong>}
            {file.properties_changed && (
              <div>Изменились служебные свойства HDFS</div>
            )}
            {compare && (
              <div>
                Ранее · <FileMeta info={file.before} />
              </div>
            )}
            <div>
              Сейчас · <FileMeta info={file.after} />
            </div>
          </div>
        ))}
    </details>
  );
}

function CatalogView({
  data,
  compare,
  saving,
  setSaving,
  onSaved,
}: {
  data: Catalog;
  compare: boolean;
  saving: boolean;
  setSaving: (busy: boolean) => void;
  onSaved: Props["onSaved"];
}) {
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState("name");
  const [branch, setBranch] = useState<string[]>([]);
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState(new Set<string>());
  const [error, setError] = useState<unknown>();
  const [saved, setSaved] = useState("");
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  const cache = useQueryClient();
  const active = data.partitions.filter((r) => r.files.some((f) => f.after));
  const scope = totals(active);
  const visible = data.partitions.filter(
    (row) =>
      (!filter ||
        row.status === filter ||
        (filter === "delta" &&
          (row.status === "ADDED" || row.status === "MODIFIED"))) &&
      (!search ||
        [label(row), ...row.files.map((f) => f.path)].some((s) =>
          s.toLocaleLowerCase().includes(search.toLocaleLowerCase()),
        )),
  );
  const inBranch = visible.filter((row) =>
    branch.every((key, i) => row.keys[i] && segment(row.keys[i]) === key),
  );
  const children = new Map<string, number>();
  for (const row of inBranch) {
    const key = row.keys[branch.length];
    if (key) {
      const text = segment(key);
      children.set(text, (children.get(text) ?? 0) + 1);
    }
  }
  const sorted = inBranch.sort(
    (a, b) =>
      (sort === "size"
        ? b.bytes - a.bytes
        : sort === "files"
          ? b.file_count - a.file_count
          : 0) || label(a).localeCompare(label(b)),
  );
  const current = sorted.slice(page * pageSize, (page + 1) * pageSize);
  const canSelect = (row: Partition) =>
    row.selectable &&
    !data.stale &&
    row.status !== "DELETED" &&
    row.files.some((f) => f.after);
  const candidates = (rows: Partition[]) => rows.filter(canSelect);
  const chosen = active.filter((r) => selected.has(r.id) && canSelect(r));
  const summary = totals(chosen);
  const change = (ids: Set<string>) => {
    setSelected(ids);
    setSaved("");
    setError(undefined);
  };
  const replace = (rows: Partition[]) =>
    change(new Set(candidates(rows).map((r) => r.id)));
  const move = (path: string[]) => {
    setBranch(path);
    setPage(0);
  };
  async function save() {
    if (pending.current || !chosen.length || chosen.length !== selected.size)
      return;
    const controller = new AbortController();
    pending.current = controller;
    setSaving(true);
    setError(undefined);
    try {
      const result = await request<{
        id: string;
        source_id: string;
        object_index: number;
      }>(
        endpoint + "partition-selection",
        "POST",
        {
          snapshot_id: data.snapshot_id,
          object_index: data.object_index,
          partition_ids: chosen.map((r) => r.id),
        },
        controller.signal,
      );
      if (
        !result.id ||
        result.source_id !== data.source_id ||
        result.object_index !== 0
      )
        throw Error();
      for (const kind of ["connection-snapshots", "metadata-history"])
        void cache.invalidateQueries({ queryKey: [kind, data.source_id] });
      if (!controller.signal.aborted) {
        setSaved(result.id);
        onSaved(result.id);
      }
    } catch (e) {
      if (!controller.signal.aborted) setError(e);
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setSaving(false);
    }
  }
  return (
    <fieldset disabled={saving}>
      <p>
        <strong>
          {data.scope} · {data.format.toUpperCase()}
        </strong>{" "}
        · {new Date(data.collected_at).toLocaleString("ru-RU")} ·{" "}
        {data.completeness} ·{" "}
        {data.inventory_complete
          ? "Инвентаризация области подтверждена"
          : "Полнота области не подтверждена"}
      </p>
      <p>
        В текущем снимке · групп {active.length} · файлов {scope.files} ·{" "}
        {scope.bytes}
      </p>
      {data.stale && (
        <p role="alert">Снимок устарел. Для выбора создайте новый снимок.</p>
      )}
      <details>
        <summary>
          Схема · {data.columns.length} полей{" "}
          {data.schema_status &&
            "· " +
              {
                SAME: "совпадает",
                CHANGED: "изменилась",
                UNKNOWN: "недостаточно данных",
              }[data.schema_status]}
        </summary>
        <div className="part-grid">
          {data.previous_columns && (
            <div>
              Ранее
              <Schema columns={data.previous_columns} />
            </div>
          )}
          <div>
            Сейчас
            <Schema columns={data.columns} />
          </div>
        </div>
      </details>
      {compare && (
        <p className="muted">
          Изменения показаны от предыдущего снимка к текущему. Сравниваются
          метаданные. Совпадение не доказывает равенство содержимого.
          Отсутствующие файлы не удаляются из Target. Для выбора добавленных или
          изменённых групп задайте состояние и нажмите «Выбрать все результаты».
        </p>
      )}
      <div className="part-grid">
        <label>
          Поиск партиций и файлов
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(0);
            }}
          />
        </label>
        {compare && (
          <label>
            Состояние партиции
            <select
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setPage(0);
              }}
            >
              <option value="">Все состояния</option>
              <option value="delta">Добавлены и изменены</option>
              {Object.entries(statuses).map(([v, name]) => (
                <option key={v} value={v}>
                  {name} · {v}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Сортировка партиций
          <select
            value={sort}
            onChange={(e) => {
              setSort(e.target.value);
              setPage(0);
            }}
          >
            <option value="name">По пути</option>
            <option value="files">Больше файлов</option>
            <option value="size">Больший объём</option>
          </select>
        </label>
      </div>
      <nav className="part-tree" aria-label="Дерево партиций">
        <div className="actions">
          <button type="button" onClick={() => move([])}>
            Все ветви
          </button>
          {branch.map((s, i) => (
            <button
              type="button"
              key={i}
              onClick={() => move(branch.slice(0, i + 1))}
            >
              <ChevronRight size="1em" />
              <bdi>{s}</bdi>
            </button>
          ))}
        </div>
        <div className="part-folders">
          {[...children].map(([key, count]) => (
            <button
              type="button"
              key={key}
              onClick={() => move([...branch, key])}
            >
              <Folder size="1em" />
              <bdi>{key}</bdi> ({count})
            </button>
          ))}
        </div>
      </nav>
      <p>
        Найдено групп · {sorted.length}. Групповой выбор заменяет прежнее
        выделение. Учитываются целые партиции, даже при поиске по имени файла.
      </p>
      <div className="actions">
        <button
          type="button"
          disabled={!candidates(current).length}
          onClick={() => replace(current)}
        >
          Выбрать страницу ({candidates(current).length})
        </button>
        <button
          type="button"
          disabled={!candidates(sorted).length}
          onClick={() => replace(sorted)}
        >
          {branch.length
            ? "Выбрать результаты ветви"
            : "Выбрать все результаты"}{" "}
          ({candidates(sorted).length})
        </button>
      </div>
      <div role="table" aria-label="Партиции" className="part-table">
        {current.map((r) => (
          <div key={r.id} role="row" className="part-row">
            <div role="cell">
              <label>
                <input
                  type="checkbox"
                  disabled={!canSelect(r)}
                  checked={selected.has(r.id)}
                  onChange={(e) => {
                    const ids = new Set(selected);
                    if (e.target.checked) ids.add(r.id);
                    else ids.delete(r.id);
                    change(ids);
                  }}
                />
                <bdi>{label(r)}</bdi>
              </label>
              {r.status && (
                <small className="part-state" data-state={r.status}>
                  {r.status} · {statuses[r.status]}
                </small>
              )}
            </div>
            <div role="cell">
              Файлов · {r.file_count}
              <br />
              {bytes(r.bytes)}
            </div>
            <div role="cell">
              <FileDetails row={r} compare={compare} />
            </div>
          </div>
        ))}
      </div>
      {!sorted.length && <p>Нет партиций по заданным условиям.</p>}
      {sorted.length > pageSize && (
        <div className="actions">
          <button
            type="button"
            disabled={!page}
            onClick={() => setPage(page - 1)}
          >
            Предыдущая
          </button>
          <span>
            Страница {page + 1} из {Math.ceil(sorted.length / pageSize)}
          </span>
          <button
            type="button"
            disabled={(page + 1) * pageSize >= sorted.length}
            onClick={() => setPage(page + 1)}
          >
            Следующая
          </button>
        </div>
      )}
      <div className="part-summary">
        <strong role="status">
          Выбрано групп · {chosen.length} · файлов {summary.files} · к чтению{" "}
          {summary.bytes}
        </strong>
        {chosen.length > 0 && (
          <details>
            <summary>
              Проверить выбор · вне страницы{" "}
              {chosen.filter((row) => !current.includes(row)).length}
            </summary>
            <ul>
              {chosen.map((p) => (
                <li key={p.id}>
                  <bdi>{label(p)}</bdi> · {p.file_count}
                </li>
              ))}
            </ul>
          </details>
        )}
        <div className="actions">
          <button
            type="button"
            disabled={!selected.size}
            onClick={() => change(new Set())}
          >
            Снять выделение
          </button>
          <button
            type="button"
            className="primary"
            disabled={
              !chosen.length || saved !== "" || selected.size !== chosen.length
            }
            onClick={() => void save()}
          >
            Сохранить выбор как снимок
          </button>
        </div>
        {error !== undefined && <ErrorBox error={error} />}
        {saved && (
          <p role="status">
            Сохранён снимок {saved}.{" "}
            <a
              target="_blank"
              rel="noopener noreferrer"
              href={
                "/pipelines?" +
                new URLSearchParams({
                  selection: saved,
                  source: data.source_id,
                })
              }
            >
              Создать поток с этим Source
            </a>
          </p>
        )}
      </div>
    </fieldset>
  );
}
