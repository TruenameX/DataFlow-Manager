import { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Database,
  Plus,
  RefreshCw,
  Pencil,
  Trash2,
  PlugZap,
  ArrowUpDown,
} from "lucide-react";
import { useSources, useSource } from "../api/queries";
import { type Source, categories } from "../api/client";
import { ErrorBox, IconButton, Status } from "../components/ui";
import { useSession } from "../stores/workspace";
import { runCheck } from "./check";
export function SourceActions({
  source,
  edit,
  remove,
}: {
  source: Source;
  edit: (s: Source) => void;
  remove: (s: Source) => void;
}) {
  const running = useSession((s) => s.checks[source.id]?.code === "running");
  return (
    <div className="actions">
      <IconButton
        icon={PlugZap}
        label={`Проверить ${source.name}`}
        onClick={() => void runCheck(source)}
        disabled={running}
      />
      <IconButton
        icon={Pencil}
        label={`Редактировать ${source.name}`}
        onClick={() => edit(source)}
      />
      <IconButton
        icon={Trash2}
        label={`Удалить ${source.name}`}
        onClick={() => remove(source)}
      />
    </div>
  );
}
export function Catalog({
  open,
  create,
  edit,
  remove,
}: {
  open: (id: string) => void;
  create: () => void;
  edit: (s: Source) => void;
  remove: (s: Source) => void;
}) {
  const query = useSources();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("all");
  const [sort, setSort] = useState<keyof Source>("name");
  const [desc, setDesc] = useState(false);
  const checks = useSession((s) => s.checks);
  const sources = (query.data ?? [])
    .filter((s) =>
      [s.name, s.host, s.database, s.username].some((v) =>
        v.toLowerCase().includes(search.toLowerCase()),
      ),
    )
    .filter(
      (s) =>
        filter === "all" ||
        (filter === "unchecked"
          ? !checks[s.id]
          : filter === "success"
            ? checks[s.id]?.code === "success" &&
              checks[s.id]?.version === s.updated_at
            : checks[s.id] && checks[s.id].code !== "success"),
    )
    .sort(
      (a, b) =>
        (typeof a[sort] === "number"
          ? Number(a[sort]) - Number(b[sort])
          : String(a[sort]).localeCompare(String(b[sort]))) * (desc ? -1 : 1),
    );
  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">WORKSPACE / SOURCES</div>
          <h1>Источники данных</h1>
          <p className="muted">PostgreSQL · другие подключения доступны в Коннекторах</p>
        </div>
        <button className="primary" onClick={create}>
          <Plus size={16} />
          Новый источник
        </button>
      </div>
      <div className="toolbar">
        <a className="button" href="/connectors">Выбрать тип подключения</a>
        <input
          aria-label="Поиск в каталоге"
          placeholder="Поиск по названию, host, database…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          aria-label="Фильтр проверок"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="all">Все состояния</option>
          <option value="unchecked">Не проверены</option>
          <option value="success">Успех</option>
          <option value="errors">Другие результаты</option>
        </select>
        <IconButton
          icon={RefreshCw}
          label="Обновить каталог"
          onClick={() => void query.refetch()}
        />
      </div>
      {query.isPending ? (
        <p role="status">Загрузка источников…</p>
      ) : query.isError ? (
        <ErrorBox error={query.error} retry={() => void query.refetch()} />
      ) : !query.data.length ? (
        <div className="empty">
          <Database size={32} />
          <h2>Добавьте первый источник</h2>
          <p>Сохраните параметры подключения для явной проверки.</p>
          <button className="primary" onClick={create}>
            Создать источник
          </button>
        </div>
      ) : (
        <>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {(
                    ["name", "host", "port", "database", "username"] as const
                  ).map((key, i) => (
                    <th
                      key={key}
                      aria-sort={
                        sort === key
                          ? desc
                            ? "descending"
                            : "ascending"
                          : "none"
                      }
                    >
                      <button
                        onClick={() => {
                          setSort(key);
                          setDesc(sort === key ? !desc : false);
                        }}
                      >
                        {
                          ["Название", "Host", "Port", "Database", "Username"][
                            i
                          ]
                        }
                        <ArrowUpDown size={12} />
                      </button>
                    </th>
                  ))}
                  <th>Тип</th>
                  <th>Последняя проверка</th>
                  <th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {sources.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <button
                        className="text-button source-name"
                        data-tooltip={s.name}
                        onClick={() => open(s.id)}
                      >
                        <Database size={16} />
                        <span>{s.name}</span>
                      </button>
                    </td>
                    <td className="mono">{s.host}</td>
                    <td className="mono">{s.port}</td>
                    <td className="mono">{s.database}</td>
                    <td className="mono">{s.username}</td>
                    <td>
                      <span className="type-label">PostgreSQL</span>
                    </td>
                    <td>
                      <Status source={s} />
                    </td>
                    <td>
                      <SourceActions source={s} edit={edit} remove={remove} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!sources.length && (
            <p className="empty">По вашему запросу ничего не найдено</p>
          )}
          <div className="table-footer">
            {sources.length} из {query.data.length} источников · результаты
            проверок относятся к текущей сессии
          </div>
        </>
      )}
    </section>
  );
}
export function SourceDetail({
  id,
  edit,
  remove,
}: {
  id: string;
  edit: (s: Source) => void;
  remove: (s: Source) => void;
}) {
  const query = useSource(id);
  const [tab, setTab] = useState("overview");
  const check = useSession((s) => s.checks[id]);
  if (query.isPending)
    return (
      <section className="page" role="status">
        Загрузка источника…
      </section>
    );
  if (query.isError)
    return (
      <section className="page">
        <ErrorBox error={query.error} retry={() => void query.refetch()} />
      </section>
    );
  const source = query.data;
  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">POSTGRESQL / SOURCE</div>
          <h1>
            <Database size={24} />
            {source.name}
          </h1>
          <p className="muted mono">
            {source.host}:{source.port} / {source.database}
          </p>
        </div>
        <SourceActions source={source} edit={edit} remove={remove} />
      </div>
      <div className="subtabs" role="tablist" aria-label="Раздел источника">
        <button
          role="tab"
          aria-selected={tab === "overview"}
          onClick={() => setTab("overview")}
        >
          Параметры
        </button>
        <button
          role="tab"
          aria-selected={tab === "check"}
          onClick={() => setTab("check")}
        >
          Connection Check
        </button>
      </div>
      {tab === "overview" ? (
        <>
          <h2>Параметры подключения</h2>
          <dl className="details">
            {(
              [
                "host",
                "port",
                "database",
                "username",
                "created_at",
                "updated_at",
              ] as const
            ).map((key) => (
              <div key={key}>
                <dt>{key}</dt>
                <dd className="mono">{source[key]}</dd>
              </div>
            ))}
          </dl>
          <h2>Безопасность</h2>
          <div className="security-note">
            Пароль хранится на сервере в зашифрованном виде и не возвращается
            API. TLS verify-full и сетевая allowlist управляются конфигурацией
            сервера.
          </div>
        </>
      ) : (
        <>
          <h2>Проверка сохранённой конфигурации</h2>
          <p className="muted">
            Проверка запускается только по вашей команде. Она не является
            непрерывным мониторингом.
          </p>
        </>
      )}
      <div className="check-summary">
        <div>
          <h2>Последняя проверка текущей сессии</h2>
          <Status source={source} />
          {check && (
            <p className="muted">
              {new Date(check.at).toLocaleTimeString("ru")}
              {check.duration !== undefined &&
                ` · HTTP-операция: ${(check.duration / 1000).toFixed(2)} с`}
            </p>
          )}
          {check?.version !== undefined &&
            check.version !== source.updated_at && (
              <p>Конфигурация изменилась после запуска проверки.</p>
            )}
        </div>
        <button
          className="primary"
          disabled={check?.code === "running"}
          onClick={() => void runCheck(source)}
        >
          <PlugZap size={16} />
          {check?.code === "running"
            ? categories.running
            : "Проверить подключение"}
        </button>
      </div>
      <p className="muted small">
        Проверяется сохранённая конфигурация. Сервер не предоставляет внутренние
        этапы или серверную длительность.
      </p>
    </section>
  );
}
