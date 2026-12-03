import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Database, FileCode2, PanelLeftClose } from "lucide-react";
import { useSources } from "../../api/queries";
import { ErrorBox, IconButton } from "../../components/ui";
import { usePreferences } from "../../stores/workspace";
import { metadataApi, kinds, type Snapshot } from "./api";
import { useMetadata } from "./store";
export function MetadataExplorer() {
  const sources = useSources();
  const [filter, setFilter] = useState("");
  const ui = useMetadata();
  return (
    <>
      <div className="panel-title">
        <strong>МЕТАДАННЫЕ</strong>
        <IconButton
          icon={PanelLeftClose}
          label="Свернуть Explorer"
          onClick={() => usePreferences.getState().set({ explorer: false })}
        />
      </div>
      <div className="metadata-tree">
        <input
          aria-label="Поиск источников метаданных"
          placeholder="Фильтр источников…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <p className="small muted">
          Сохранённые снимки · без подключения к источнику
        </p>
        {sources.isError && <ErrorBox error={sources.error} />}
        {sources.data
          ?.filter((s) =>
            [s.name, s.database, s.host].some((v) =>
              v.toLowerCase().includes(filter.toLowerCase()),
            ),
          )
          .map((source) => (
            <details
              key={source.id}
              open={ui.source === source.id}
              onToggle={(e) => {
                if (e.currentTarget.open && ui.source !== source.id)
                  ui.selectSource(source.id);
              }}
            >
              <summary>
                <Database />
                {source.name}
              </summary>
              {ui.source === source.id && (
                <TreeSource source={source.id} database={source.database} />
              )}
            </details>
          ))}
        {!sources.isPending && !sources.data?.length && (
          <p>Зарегистрируйте источник в каталоге.</p>
        )}
      </div>
    </>
  );
}
function TreeSource({
  source,
  database,
}: {
  source: string;
  database: string;
}) {
  const ui = useMetadata();
  const history = useQuery({
    queryKey: ["metadata", "history", source],
    queryFn: () => metadataApi.history(source),
    retry: false,
  });
  const snapshot =
    history.data?.find((s) => s.id === ui.snapshot) ?? history.data?.[0];
  return (
    <div className="tree-children">
      <strong>{database}</strong>
      {history.isPending ? (
        <p>Загрузка…</p>
      ) : history.isError ? (
        <ErrorBox error={history.error} />
      ) : !snapshot ? (
        <p className="small muted">
          Снимков пока нет. Загрузите метаданные в workspace.
        </p>
      ) : (
        snapshot.scope.map((schema) => (
          <details key={schema}>
            <summary>{schema}</summary>
            <div className="tree-children">
              {Object.entries(kinds).map(([kind, label]) => (
                <Group
                  key={kind}
                  source={source}
                  snapshot={snapshot}
                  schema={schema}
                  kind={kind}
                  label={label}
                />
              ))}
            </div>
          </details>
        ))
      )}
    </div>
  );
}
function Group({
  source,
  snapshot,
  schema,
  kind,
  label,
}: {
  source: string;
  snapshot: Snapshot;
  schema: string;
  kind: string;
  label: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [offset, setOffset] = useState(0);
  useEffect(() => setOffset(0), [snapshot.id]);
  const ui = useMetadata();
  const query = useQuery({
    queryKey: ["metadata", "tree", snapshot.id, schema, kind, offset],
    queryFn: () =>
      metadataApi.objects(snapshot.id, { schema, kind, offset, limit: 50 }),
    enabled: expanded,
    retry: false,
  });
  return (
    <details onToggle={(e) => setExpanded(e.currentTarget.open)}>
      <summary>{label}</summary>
      {expanded && (
        <div className="tree-children">
          {query.isPending ? (
            <p>Загрузка…</p>
          ) : query.isError ? (
            <ErrorBox error={query.error} />
          ) : query.data?.length ? (
            query.data.map((obj) => (
              <div key={obj.id} className="metadata-tree-object">
                <button
                  data-tooltip={schema + "." + obj.name}
                  onClick={() =>
                    ui.open({
                      source,
                      snapshot: snapshot.id,
                      index: obj.id,
                      name: obj.name,
                    })
                  }
                >
                  <FileCode2 />
                  {obj.name}
                </button>
                <details className="metadata-object-menu">
                  <summary aria-label={"Меню объекта " + obj.name}>⋯</summary>
                  <button
                    onClick={() =>
                      ui.open({
                        source,
                        snapshot: snapshot.id,
                        index: obj.id,
                        name: obj.name,
                      })
                    }
                  >
                    Открыть во вкладке
                  </button>
                </details>
              </div>
            ))
          ) : (
            <p className="small muted">Нет видимых объектов</p>
          )}
          <div className="actions">
            {offset > 0 && (
              <button onClick={() => setOffset(offset - 50)}>Назад</button>
            )}
            {query.data?.length === 50 && (
              <button onClick={() => setOffset(offset + 50)}>Далее</button>
            )}
          </div>
        </div>
      )}
    </details>
  );
}
