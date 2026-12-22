import { StorageExplorer } from "../connectors/StorageExplorer";
import { isStorage, storageReady, type Profile } from "../connectors/storage";
import { useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { request } from "../../api/client";
import { nativeDatasetPath, type Connection } from "../connectors/Manager";
import { useSources } from "../../api/queries";
import { metadataApi } from "../metadata/api";
import { pipelineApi } from "./api";
import type { Binding } from "./types";
import { ErrorBox } from "../../components/ui";
export function BindingPicker({
  binding,
  onChange,
  target = false,
}: {
  binding: Binding | null;
  onChange: (b: Binding) => void;
  target?: boolean;
}) {
  const callback = useRef(onChange);
  callback.current = onChange;
  const mounted = useRef(true);
  const generation = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      generation.current++;
    };
  }, []);
  const sources = useSources();
  const connections = useQuery({
    queryKey: ["connections"],
    queryFn: () => request<Connection[]>("/api/v1/connections"),
    retry: false,
  });
  const profiles = useQuery({
    queryKey: ["connectors"],
    queryFn: () => request<Profile[]>("/api/v1/connectors"),
    enabled: connections.data?.some((c) => isStorage(c.connector_id)) ?? false,
    retry: false,
  });
  const [source, setSource] = useState(
    binding?.connector_id === "teradata" ? "" : (binding?.source_id ?? ""),
  );
  const [snapshot, setSnapshot] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const selectedConnection = connections.data?.find(
    (c) => c.source_id === source,
  );
  const fileSource =
    selectedConnection && isStorage(selectedConnection.connector_id);
  const allowed =
    !fileSource ||
    (selectedConnection.read_enabled &&
      storageReady(selectedConnection.connector_id, profiles.data));
  const sourceKnown =
    !!selectedConnection || !!sources.data?.some((item) => item.id === source);
  const generic =
    !!selectedConnection && selectedConnection.connector_id !== "postgresql";
  const snapshots = useQuery({
    queryKey: ["metadata-history", source],
    queryFn: () =>
      generic
        ? request<Awaited<ReturnType<typeof metadataApi.history>>>(
            `/api/v1/connections/${source}/snapshots`,
          )
        : metadataApi.history(source),
    enabled: !!source && sourceKnown,
    retry: false,
  });
  const objects = useQuery({
    queryKey: ["pipeline-objects", snapshot, search, offset],
    queryFn: async () => {
      if (!generic)
        return metadataApi.objects(snapshot, { search, offset, limit: 50 });
      const saved = await request<{
        payload: {
          objects: {
            name: string;
            kind: string;
            path?: string[][];
            file_spec?: unknown;
            schema?: string;
            database?: string;
          }[];
        };
      }>(`/api/v1/connector-snapshots/${snapshot}`);
      return saved.payload.objects
        .map((o, id) => ({
          id,
          name: nativeDatasetPath(o),
          kind: o.kind,
          legacyManifest:
            !o.file_spec &&
            o.path?.some(([key, value]) => key === "manifest" && !!value),
          schema: "",
        }))
        .filter((o) =>
          o.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()),
        )
        .slice(offset, offset + 50);
    },
    enabled: !!snapshot,
    retry: false,
  });
  async function choose(index: number) {
    const request = ++generation.current;
    setBusy(true);
    setError(undefined);
    try {
      const binding = await pipelineApi.binding(source, snapshot, index);
      if (mounted.current && request === generation.current)
        callback.current(binding);
    } catch (e) {
      if (mounted.current && request === generation.current) setError(e);
    } finally {
      if (mounted.current && request === generation.current) setBusy(false);
    }
  }
  return (
    <section className="binding-picker">
      <h3>{target ? "Целевая структура" : "Источник данных"}</h3>
      {binding && !target && <SelectionSummary binding={binding} />}
      {binding && (
        <p className="badge neutral">
          {binding.path
            ? nativeDatasetPath(binding)
            : `${binding.schema}.${binding.name}`}{" "}
          {binding.format && " · " + binding.format.toUpperCase()} · сохранённый
          снимок {binding.snapshot_id.slice(0, 8)}
        </p>
      )}
      <label>
        Подключение
        <select
          aria-label="Подключение"
          value={source}
          onChange={(e) => {
            generation.current++;
            setBusy(false);
            setSource(e.target.value);
            setSnapshot("");
            setSearch("");
            setOffset(0);
            setError(undefined);
          }}
        >
          <option value="">Выберите подключение</option>
          {[
            ...(sources.data ?? []),
            ...(connections.data ?? [])
              .filter(
                (c) =>
                  c.connector_id !== "postgresql" &&
                  c.connector_id !== "teradata" &&
                  (!isStorage(c.connector_id) ||
                    storageReady(c.connector_id, profiles.data)),
              )
              .map((c) => ({ id: c.source_id, name: c.name })),
          ].map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
      {fileSource && allowed && (
        <details key={source}>
          <summary>
            {target
              ? "Новое файловое назначение"
              : "Выбрать файлы и настроить схему"}
          </summary>
          <StorageExplorer
            source={selectedConnection}
            availableFormats={
              profiles.data?.find(
                (p) => p.connector_id === selectedConnection.connector_id,
              )?.available_formats
            }
            target={target}
            onSaved={(id) => {
              generation.current++;
              setBusy(false);
              setSearch("");
              setOffset(0);
              setSnapshot(id);
            }}
          />
        </details>
      )}
      {!allowed && <p role="alert">Профиль хранилища недоступен.</p>}
      <label>
        Снимок
        <select
          aria-label="Снимок"
          value={snapshot}
          onChange={(e) => {
            generation.current++;
            setBusy(false);
            setSnapshot(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">Выберите сохранённый снимок</option>
          {snapshots.data?.map((s) => (
            <option key={s.id} value={s.id}>
              {new Date(s.collected_at).toLocaleString()} · {s.completeness}
              {s.stale ? " · устарел" : ""}
            </option>
          ))}
        </select>
      </label>
      {snapshot && (
        <>
          <label>
            Поиск объектов
            <input
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setOffset(0);
              }}
            />
          </label>
          <div className="pipeline-object-list">
            {objects.isLoading
              ? "Загрузка…"
              : objects.data
                  ?.filter((o) =>
                    target
                      ? ["table", "partitioned_table", "files"].includes(o.kind)
                      : [
                          "table",
                          "partitioned_table",
                          "view",
                          "materialized_view",
                          "object",
                          ...(selectedConnection?.connector_id === "s3" &&
                          "legacyManifest" in o &&
                          o.legacyManifest
                            ? ["files"]
                            : []),
                          "partitioned_dataset",
                        ].includes(o.kind),
                  )
                  .map((o) => (
                    <button
                      key={o.id}
                      disabled={busy || !allowed}
                      onClick={() => void choose(o.id)}
                    >
                      {o.schema ? `${o.schema}.${o.name}` : o.name}
                      <small>{o.kind}</small>
                    </button>
                  ))}
          </div>
          <div className="actions">
            <button
              disabled={!offset}
              onClick={() => setOffset(Math.max(0, offset - 50))}
            >
              Назад
            </button>
            <button
              disabled={(objects.data?.length ?? 0) < 50}
              onClick={() => setOffset(offset + 50)}
            >
              Далее
            </button>
          </div>
        </>
      )}
      {(error ||
        sources.error ||
        connections.error ||
        snapshots.error ||
        objects.error) && (
        <ErrorBox
          error={
            error ||
            sources.error ||
            connections.error ||
            snapshots.error ||
            objects.error
          }
        />
      )}
      <small>
        Только Metadata Repository. Подключение к внешней БД не выполняется.
      </small>
    </section>
  );
}

export function SelectionSummary({ binding }: { binding: Binding }) {
  const lake = binding.file_spec?.lakehouse_spec;
  if (lake)
    return (
      <p className="muted" style={{ overflowWrap: "anywhere" }}>
        Iceberg · {binding.name} · снимок {lake.snapshot ?? "пусто"} · схема{" "}
        {lake.schema_id} · файлов {lake.files} · {lake.bytes} Б
      </p>
    );
  const selection = binding.file_spec?.hdfs_selection;
  if (!selection) return null;
  return (
    <p className="muted" style={{ overflowWrap: "anywhere" }}>
      HDFS · {binding.name} · снимок {binding.snapshot_id.slice(0, 8)} ·
      партиций {selection.partitions} · файлов {selection.indices.length} ·{" "}
      {selection.bytes.toLocaleString("ru-RU")} Б
    </p>
  );
}
