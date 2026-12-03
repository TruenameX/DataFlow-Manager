import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { request } from "../../api/client";
import { useSources } from "../../api/queries";
import { ErrorBox } from "../../components/ui";
import { useMetadata } from "./store";
import { kinds } from "./api";
interface Hit {
  snapshot: string;
  source_id: string;
  source_name: string;
  object: number | null;
  schema: string;
  name: string;
  kind: string;
}
export function MetadataSearch() {
  const [search, setSearch] = useState("");
  const [source, setSource] = useState("");
  const [kind, setKind] = useState("");
  const [offset, setOffset] = useState(0);
  const sources = useSources();
  const ui = useMetadata();
  const query = useQuery({
    queryKey: ["metadata", "global-search", search, source, kind, offset],
    queryFn: () =>
      request<Hit[]>(
        "/api/v1/metadata/search?" +
          new URLSearchParams({
            search,
            offset: String(offset),
            ...(source ? { source } : {}),
            ...(kind ? { kind } : {}),
          }),
      ),
    enabled: search.length > 0,
    retry: false,
  });
  return (
    <details className="metadata-global-search">
      <summary>Поиск по сохранённым метаданным всех источников</summary>
      <div className="metadata-filters">
        <label>
          Найти источник, схему, объект или атрибут
          <input
            aria-label="Глобальный поиск метаданных"
            maxLength={200}
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
          />
        </label>
        <label>
          Область поиска
          <select
            value={source}
            onChange={(e) => {
              setSource(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">Все источники</option>
            {sources.data?.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Тип результата
          <select
            value={kind}
            onChange={(e) => {
              setKind(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">Все типы</option>
            {Object.entries({
              source: "Источники",
              schema: "Схемы",
              ...kinds,
            }).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>
      {query.isError && <ErrorBox error={query.error} />}
      {search && query.isPending ? (
        <p>Поиск в repository…</p>
      ) : (
        search && (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Источник</th>
                    <th>Объект / схема</th>
                    <th>Тип</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data?.map((hit, i) => (
                    <tr key={i}>
                      <td>{hit.source_name}</td>
                      <td>
                        <button
                          className="link"
                          onClick={() => {
                            if (hit.object !== null)
                              ui.open({
                                source: hit.source_id,
                                snapshot: hit.snapshot,
                                index: hit.object,
                                name: hit.name,
                              });
                            else {
                              ui.selectSource(hit.source_id);
                              ui.selectSnapshot(hit.snapshot);
                            }
                          }}
                        >
                          {hit.schema && hit.kind !== "schema"
                            ? hit.schema + "."
                            : ""}
                          {hit.name}
                        </button>
                      </td>
                      <td>{hit.kind}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!query.data?.length && <p>Ничего не найдено.</p>}
            <div className="actions">
              <button
                disabled={!offset}
                onClick={() => setOffset(offset - 100)}
              >
                Предыдущие результаты
              </button>
              <button
                disabled={query.data?.length !== 100}
                onClick={() => setOffset(offset + 100)}
              >
                Следующие результаты
              </button>
            </div>
          </>
        )
      )}
    </details>
  );
}
