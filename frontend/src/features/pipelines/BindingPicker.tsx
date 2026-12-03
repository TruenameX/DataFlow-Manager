import { useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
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
  const [source, setSource] = useState(binding?.source_id ?? "");
  const [snapshot, setSnapshot] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const snapshots = useQuery({
    queryKey: ["metadata-history", source],
    queryFn: () => metadataApi.history(source),
    enabled: !!source,
    retry: false,
  });
  const objects = useQuery({
    queryKey: ["pipeline-objects", snapshot, search, offset],
    queryFn: () => metadataApi.objects(snapshot, { search, offset, limit: 50 }),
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
      {binding && (
        <p className="badge neutral">
          {binding.schema}.{binding.name} · сохранённый снимок{" "}
          {binding.snapshot_id.slice(0, 8)}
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
          }}
        >
          <option value="">Выберите подключение</option>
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
                      ? ["table", "partitioned_table"].includes(o.kind)
                      : [
                          "table",
                          "partitioned_table",
                          "view",
                          "materialized_view",
                        ].includes(o.kind),
                  )
                  .map((o) => (
                    <button
                      key={o.id}
                      disabled={busy}
                      onClick={() => void choose(o.id)}
                    >
                      {o.schema}.{o.name}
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
      {(error || snapshots.error || objects.error) && (
        <ErrorBox error={error || snapshots.error || objects.error} />
      )}
      <small>
        Только Metadata Repository. Подключение к внешней БД не выполняется.
      </small>
    </section>
  );
}
