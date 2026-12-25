import { RemoteMonitor } from "./Backends";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog, ErrorBox } from "../../components/ui";
import { useSession } from "../../stores/workspace";
import {
  executionApi,
  states,
  terminal,
  errorText,
  type Run,
  type Plan,
  type Outcome,
} from "./api";
import { useExecutionUI } from "./store";
import { Destination } from "./Prepare";
const Graph = lazy(() => import("./Graph"));

const date = (value: string | null) =>
  value ? new Date(value).toLocaleString("ru") : "—";
function duration(run: Run) {
  if (!run.started_at) return "—";
  return (
    Math.max(
      0,
      Math.round(
        ((run.finished_at ? Date.parse(run.finished_at) : Date.now()) -
          Date.parse(run.started_at)) /
          1000,
      ),
    ) + " с"
  );
}
function Badge({ state }: { state: string }) {
  return (
    <span
      className={
        "badge " +
        (["SUCCEEDED", "COMMITTED", "ACKNOWLEDGED", "PUBLISHED"].includes(state)
          ? "success"
          : [
                "FAILED",
                "IN_DOUBT",
                "PARTIAL",
                "RECOVERY_REQUIRED",
                "INTERRUPTED",
              ].includes(state)
            ? "error"
            : terminal.has(state) || state === "SKIPPED"
              ? "neutral"
              : "running")
      }
    >
      {states[state] ?? state}
    </span>
  );
}

export function ExecutionExplorer() {
  const navigate = useNavigate();
  const ui = useExecutionUI();
  const recent = useQuery({
    queryKey: ["execution-recent"],
    queryFn: () => executionApi.list("limit=20"),
    retry: false,
  });
  return (
    <>
      <div className="panel-title">
        <strong>ВЫПОЛНЕНИЕ</strong>
      </div>
      <div className="explorer-list">
        <button
          className="explorer-open"
          onClick={() => navigate("/execution")}
        >
          История запусков
        </button>
        {recent.isError && <p className="muted">История недоступна</p>}
        {recent.data?.map((run) => (
          <button
            key={run.id}
            className="explorer-open"
            onClick={() => {
              ui.open(run.id, run.pipeline_name);
              navigate("/execution/" + run.id);
            }}
          >
            <span>
              <strong>{run.pipeline_name}</strong>
              <small>
                v{run.version_number} · {states[run.state]}
              </small>
            </span>
          </button>
        ))}
      </div>
      <div className="explorer-bottom">Один активный ETL · очередь 4</div>
    </>
  );
}

export function ExecutionCatalog() {
  const navigate = useNavigate();
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  const [state, setState] = useState("");
  const [sort, setSort] = useState("created_at");
  const [page, setPage] = useState(0);
  const [permissions, setPermissions] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => {
      setTerm(search);
      setPage(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [search]);
  const capability = useQuery({
    queryKey: ["execution-capabilities"],
    queryFn: executionApi.capabilities,
    retry: false,
  });
  const query = new URLSearchParams({
    offset: String(page * 50),
    limit: "50",
    sort,
    search: term,
    ...(state ? { state } : {}),
  }).toString();
  const runs = useQuery({
    queryKey: ["execution-runs", query],
    queryFn: () => executionApi.list(query),
    retry: false,
    enabled: capability.data?.enabled === true,
    refetchInterval: (q) =>
      q.state.data?.some((r) => !terminal.has(r.state)) ? 2000 : false,
  });
  return (
    <section className="page execution-workspace">
      <div className="page-heading">
        <div>
          <h1>Выполнение ETL</h1>
          <p className="muted">
            Сохранённые версии · явный запуск · подтверждённые результаты
            транзакций
          </p>
        </div>
        <div className="actions">
          <button
            onClick={() => void runs.refetch()}
            disabled={!capability.data?.enabled}
          >
            Обновить
          </button>
          <button
            onClick={() => setPermissions(true)}
            disabled={!capability.data?.enabled}
          >
            Разрешения записи
          </button>
        </div>
      </div>
      {capability.isError && (
        <ErrorBox
          error={capability.error}
          retry={() => void capability.refetch()}
        />
      )}
      {capability.data && !capability.data.enabled ? (
        <div className="empty-state">
          <h2>Execution profile выключен</h2>
          <p>
            Запустите локальный API с DATAFLOW_EXECUTION_ENABLED=true и
            настройте сетевую политику, TLS CA и каталог временных данных по
            runbook.
          </p>
        </div>
      ) : (
        <>
          {capability.data?.admission_blocked && (
            <div className="error-box" role="alert">
              Новые запуски заблокированы до сверки неопределённых результатов
              или cleanup. Автоматический повтор не выполняется.
            </div>
          )}
          <div className="toolbar">
            <input
              aria-label="Поиск запусков"
              placeholder="Название pipeline…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select
              aria-label="Состояние запусков"
              value={state}
              onChange={(e) => {
                setState(e.target.value);
                setPage(0);
              }}
            >
              <option value="">Все состояния</option>
              {Object.entries(states)
                .filter(
                  ([s]) =>
                    ![
                      "PENDING",
                      "NOT_STARTED",
                      "LOADING",
                      "COMMITTED",
                      "ROLLED_BACK",
                      "INTERRUPTED",
                      "SKIPPED",
                    ].includes(s),
                )
                .map(([s, name]) => (
                  <option key={s} value={s}>
                    {name}
                  </option>
                ))}
            </select>
            <select
              aria-label="Сортировка запусков"
              value={sort}
              onChange={(e) => {
                setSort(e.target.value);
                setPage(0);
              }}
            >
              <option value="created_at">Сначала новые</option>
              <option value="pipeline">По pipeline</option>
              <option value="state">По состоянию</option>
            </select>
          </div>
          {runs.isError ? (
            <ErrorBox error={runs.error} retry={() => void runs.refetch()} />
          ) : runs.isPending ? (
            <p role="status">Загрузка истории…</p>
          ) : !runs.data?.length ? (
            <div className="empty-state">
              <h2>Запусков пока нет</h2>
              <p>
                Откройте поток в конструкторе, сохраните версию и выберите
                «Подготовить запуск».
              </p>
              <button onClick={() => navigate("/pipelines")}>
                Открыть потоки данных
              </button>
            </div>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>run_id</th>
                    <th>Pipeline / версия</th>
                    <th>Состояние</th>
                    <th>Начало</th>
                    <th>Длительность</th>
                    <th>Прочитано¹</th>
                    <th>Commit²</th>
                    <th>Назначения</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.data.map((run) => (
                    <tr key={run.id}>
                      <td>
                        <button
                          className="link mono"
                          onClick={() => navigate("/execution/" + run.id)}
                        >
                          {run.id.slice(0, 8)}
                        </button>
                      </td>
                      <td>
                        {run.pipeline_name}
                        <small className="muted">
                          {" "}
                          · v{run.version_number} ·{" "}
                          {run.readiness?.distributed?.cluster
                            ? "Spark · " + run.readiness.distributed.cluster
                            : "DuckDB / Local"}
                        </small>
                      </td>
                      <td>
                        <Badge state={run.state} />
                      </td>
                      <td>{date(run.started_at)}</td>
                      <td>{duration(run)}</td>
                      <td>{run.metrics.rows_read ?? "—"}</td>
                      <td>
                        {run.metrics.rows_committed ?? "—"}
                        {run.metrics.rows_committed_unknown_targets
                          ? " + неизвестно"
                          : ""}
                      </td>
                      <td>
                        {run.target_outcomes?.map((t) => (
                          <span
                            className="execution-target-summary"
                            key={t.node_id}
                          >
                            {t.node_id}: {states[t.state] ?? t.state}
                          </span>
                        )) ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="form-actions">
            <button disabled={!page} onClick={() => setPage(page - 1)}>
              Предыдущая
            </button>
            <span>Страница {page + 1}</span>
            <button
              disabled={runs.data?.length !== 50}
              onClick={() => setPage(page + 1)}
            >
              Следующая
            </button>
          </div>
          <p className="muted small">
            ¹ Строки, полученные от SQL-стадий; число просмотренных сервером
            записей неизвестно. ² Подтверждённые затронутые строки назначения,
            без выдуманного процента выполнения.
          </p>
        </>
      )}
      {permissions && <Permissions close={() => setPermissions(false)} />}
    </section>
  );
}

function Permissions({ close }: { close: () => void }) {
  const q = useQuery({
    queryKey: ["execution-permissions"],
    queryFn: executionApi.permissions,
    retry: false,
  });
  const client = useQueryClient();
  const [remove, setRemove] = useState<string>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  return (
    <Dialog
      title="Разрешения записи"
      onClose={() => {
        if (!busy) close();
      }}
    >
      <p>
        По умолчанию запись запрещена. Разрешение конкретной таблицы и режима
        выдаётся в диалоге подготовки версии pipeline.
      </p>
      <p className="muted">
        Отзыв проверяется перед выдачей разрешения COMMIT. Уже разрешённый
        commit может завершиться.
      </p>
      {q.isError ? (
        <ErrorBox error={q.error} />
      ) : q.isPending ? (
        <p>Загрузка…</p>
      ) : !q.data?.length ? (
        <p>Разрешений нет.</p>
      ) : (
        q.data.map((p) => (
          <div className="execution-destination" key={p.id}>
            <strong>
              {p.schema}.{p.name}
            </strong>
            <span>{p.modes.join(", ")}</span>
            {remove === p.id ? (
              <div className="form-actions">
                <span>Отозвать разрешение?</span>
                <button
                  className="danger"
                  disabled={busy}
                  onClick={() =>
                    void (async () => {
                      setBusy(true);
                      try {
                        await executionApi.revoke(p.id);
                        await client.invalidateQueries({
                          queryKey: ["execution-permissions"],
                        });
                        setRemove(undefined);
                        useSession
                          .getState()
                          .log("info", "Разрешение ETL отозвано");
                      } catch (e) {
                        setError(e);
                      } finally {
                        setBusy(false);
                      }
                    })()
                  }
                >
                  Отозвать
                </button>
                <button disabled={busy} onClick={() => setRemove(undefined)}>
                  Отмена
                </button>
              </div>
            ) : (
              <button onClick={() => setRemove(p.id)}>Отозвать…</button>
            )}
          </div>
        ))
      )}
      {error !== undefined && <ErrorBox error={error} />}
      <div className="form-actions">
        <button disabled={busy} onClick={close}>
          Закрыть
        </button>
      </div>
    </Dialog>
  );
}

const sections = [
  "Обзор",
  "Граф выполнения",
  "Узлы",
  "Метрики",
  "События",
  "Физический план",
  "Целевые транзакции",
];
export function ExecutionDetail() {
  const { id = "" } = useParams();
  return <Detail key={id} id={id} />;
}
function Detail({ id }: { id: string }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const ui = useExecutionUI();
  const [section, setSection] = useState("Обзор");
  const [selected, setSelected] = useState<string>();
  const [eventPage, setEventPage] = useState(0);
  const [confirm, setConfirm] = useState<"start" | "cancel">();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const key = useRef<string>(crypto.randomUUID());
  const last = useRef<string | undefined>(undefined);
  const run = useQuery({
    queryKey: ["execution-run", id],
    queryFn: () => executionApi.get(id),
    retry: false,
    refetchInterval: (q) =>
      q.state.data && !terminal.has(q.state.data.state) ? 1000 : false,
  });
  const poll = run.data && !terminal.has(run.data.state) ? 1000 : false;
  const plan = useQuery({
    queryKey: ["execution-plan", id],
    queryFn: () => executionApi.plan(id),
    retry: false,
  });
  const nodes = useQuery({
    queryKey: ["execution-nodes", id],
    queryFn: () => executionApi.nodes(id),
    retry: false,
    refetchInterval: poll,
  });
  const targets = useQuery({
    queryKey: ["execution-targets", id],
    queryFn: () => executionApi.targets(id),
    retry: false,
    refetchInterval: poll,
  });
  const events = useQuery({
    queryKey: ["execution-events", id, eventPage],
    queryFn: () => executionApi.events(id, eventPage * 100),
    enabled: section === "События",
    retry: false,
    refetchInterval: poll,
  });
  useEffect(() => {
    if (run.data) ui.open(id, run.data.pipeline_name);
  }, [id, run.data?.pipeline_name]);
  useEffect(() => {
    if (run.data && last.current !== run.data.state) {
      last.current = run.data.state;
      useSession
        .getState()
        .log(
          ["FAILED", "IN_DOUBT", "PARTIAL", "RECOVERY_REQUIRED"].includes(
            run.data.state,
          )
            ? "error"
            : run.data.state === "SUCCEEDED"
              ? "success"
              : "info",
          `ETL ${id.slice(0, 8)} · ${states[run.data.state] ?? run.data.state}`,
        );
      if (terminal.has(run.data.state)) {
        void client.invalidateQueries({ queryKey: ["execution-nodes", id] });
        void client.invalidateQueries({ queryKey: ["execution-targets", id] });
        void client.invalidateQueries({ queryKey: ["execution-runs"] });
        void client.invalidateQueries({ queryKey: ["execution-recent"] });
      }
    }
  }, [run.data?.state, id]);
  const [consent, setConsent] = useState("");
  const remote = run.data?.readiness?.distributed;
  const token = remote?.fingerprint
    ? remote.operation + remote.fingerprint
    : undefined;
  async function operate() {
    if (
      confirm === "start" &&
      remote &&
      (remote.blocked ||
        consent !== token ||
        !remote.sources ||
        !remote.fingerprint)
    )
      return;
    setBusy(true);
    setError(undefined);
    try {
      const result =
        confirm === "start"
          ? await executionApi.launch(
              id,
              key.current,
              plan.data!.targets.map((t) => t.node_id),
              ...(remote
                ? [
                    {
                      cluster: remote.cluster,
                      operation: remote.operation,
                      fingerprint: remote.fingerprint!,
                      sources: remote.sources!,
                    },
                  ]
                : []),
            )
          : await executionApi.cancel(id);
      client.setQueryData(["execution-run", id], result);
      setConfirm(undefined);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  if (run.isError)
    return (
      <section className="page">
        <ErrorBox error={run.error} retry={() => void run.refetch()} />
      </section>
    );
  if (!run.data)
    return (
      <section className="page" role="status">
        Загрузка запуска…
      </section>
    );
  const record = run.data;
  return (
    <section className="page execution-workspace">
      <div className="page-heading">
        <div>
          <h1>{record.pipeline_name}</h1>
          <p className="muted">
            Версия {record.version_number} · <span className="mono">{id}</span>
          </p>
        </div>
        <div className="actions">
          <Badge state={record.state} />
          <button onClick={() => void run.refetch()}>Обновить</button>
          {record.state === "READY" && (
            <button
              className="primary"
              disabled={!plan.data || busy}
              onClick={() => {
                setConsent("");
                setConfirm("start");
              }}
            >
              {remote ? "Условия экспорта…" : "Запустить ETL…"}
            </button>
          )}
          {![
            "SUCCEEDED",
            "FAILED",
            "CANCELLED",
            "PARTIAL",
            "IN_DOUBT",
            "RECOVERY_REQUIRED",
          ].includes(record.state) && (
            <button
              disabled={record.state === "CANCEL_REQUESTED" || busy}
              onClick={() => setConfirm("cancel")}
            >
              Отменить запуск…
            </button>
          )}
        </div>
      </div>
      {record.error_code && (
        <div className="error-box" role="alert">
          {errorText(record.error_code)}{" "}
          <span className="mono small">{record.error_code}</span>
        </div>
      )}
      {record.readiness?.distributed && (
        <RemoteMonitor job={record.readiness.distributed} />
      )}
      {["IN_DOUBT", "RECOVERY_REQUIRED"].includes(record.state) && (
        <p className="error-box">
          Автоматический повтор запрещён. Нужна ручная сверка целевых транзакций
          по run_id, назначению и backend PID согласно recovery runbook.
        </p>
      )}
      <nav className="detail-tabs" aria-label="Разделы запуска">
        {sections.map((name) => (
          <button
            key={name}
            aria-current={section === name ? "page" : undefined}
            className={section === name ? "active" : ""}
            onClick={() => setSection(name)}
          >
            {name}
          </button>
        ))}
      </nav>
      {section === "Обзор" && (
        <>
          <dl className="execution-overview">
            <dt>Создан</dt>
            <dd>{date(record.created_at)}</dd>
            <dt>Начало</dt>
            <dd>{date(record.started_at)}</dd>
            <dt>Завершение</dt>
            <dd>{date(record.finished_at)}</dd>
            <dt>Длительность</dt>
            <dd>{duration(record)}</dd>
            <dt>Временные ресурсы</dt>
            <dd>
              {record.cleanup_confirmed
                ? "Очистка подтверждена"
                : "Очистка пока не подтверждена"}
            </dd>
            <dt>Спецификация SHA256</dt>
            <dd className="mono execution-path">
              {record.specification_digest}
            </dd>
          </dl>
          <p className="muted">
            Сохранённая версия неизменяема. Отдельная транзакция на каждый
            Target; распределённой атомарности и exactly-once нет.
          </p>
          <button onClick={() => navigate("/pipelines/" + record.pipeline_id)}>
            Открыть pipeline
          </button>
          {plan.data && <TargetList plan={plan.data} />}
        </>
      )}
      {section === "Граф выполнения" &&
        (plan.isError ? (
          <ErrorBox error={plan.error} />
        ) : plan.data ? (
          <>
            <p className="muted small">
              Физические стадии и отдельные целевые транзакции. Перемещайтесь по
              графу; масштаб canvas независим от масштаба интерфейса.
            </p>
            <Suspense fallback={<p>Загрузка графа…</p>}>
              <Graph
                plan={plan.data}
                nodes={nodes.data ?? []}
                outcomes={targets.data ?? []}
                select={(node) => {
                  setSelected(node);
                  setSection(
                    plan.data?.targets.some((t) => t.node_id === node)
                      ? "Целевые транзакции"
                      : "Узлы",
                  );
                }}
              />
            </Suspense>
          </>
        ) : (
          <p>Загрузка плана…</p>
        ))}
      {section === "Узлы" &&
        (nodes.isError ? (
          <ErrorBox error={nodes.error} />
        ) : (
          <>
            <label>
              Стадия
              <select
                aria-label="Выбор стадии"
                value={selected ?? ""}
                onChange={(e) => setSelected(e.target.value || undefined)}
              >
                <option value="">Все стадии</option>
                {plan.data?.stages.map((s) => (
                  <option key={s.id}>{s.id}</option>
                ))}
              </select>
            </label>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Узел</th>
                    <th>Физическая стадия</th>
                    <th>Состояние</th>
                    <th>Результат обработки · строки выхода</th>
                  </tr>
                </thead>
                <tbody>
                  {nodes.data
                    ?.filter((n) => !selected || n.stage_id === selected)
                    .map((n) => (
                      <tr key={n.node_id}>
                        <td>{n.node_id}</td>
                        <td>{n.stage_id}</td>
                        <td>
                          <Badge state={n.state} />
                        </td>
                        <td>
                          {n.metrics.grouped ? "Общая метрика: " : ""}
                          {n.metrics.rows_returned ?? "—"}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
            <p className="muted small">
              У логических узлов объединённой SQL-стадии нет независимо
              измеренных счётчиков.
            </p>
          </>
        ))}
      {section === "Метрики" && (
        <>
          <dl className="execution-overview">
            {[
              ["rows_read", "Получено от Source SQL"],
              ["rows_transferred", "Передано в целевые транзакции"],
              ["rows_committed", "Подтверждённые затронутые строки"],
              [
                "rows_committed_unknown_targets",
                "Target с неизвестным числом строк",
              ],
              ["batches", "Пакеты извлечения"],
              ["peak_batch_rows", "Максимальный пакет, строк"],
              ["peak_batch_bytes", "Максимальный пакет, байт"],
            ].map(([key, title]) => (
              <div key={key}>
                <dt>{title}</dt>
                <dd>{record.metrics[key] ?? "—"}</dd>
              </div>
            ))}
          </dl>
          <p className="muted">
            Внутри незавершённой транзакции строки не считаются подтверждёнными.
            Обработка измеряется по выходам физических стадий во вкладке «Узлы»;
            внутренние сканирования SQL не измеряются. Insert/update отдельно не
            подсчитываются. Эффекты серверных триггеров вне прямого счётчика не
            наблюдаются.
          </p>
        </>
      )}
      {section === "События" &&
        (events.isError ? (
          <ErrorBox error={events.error} />
        ) : (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Время</th>
                    <th>Уровень</th>
                    <th>Стадия / узел</th>
                    <th>Код события</th>
                  </tr>
                </thead>
                <tbody>
                  {events.data?.map((e) => (
                    <tr key={e.sequence}>
                      <td>{date(e.created_at)}</td>
                      <td>{e.level}</td>
                      <td>{e.stage_id ?? "—"}</td>
                      <td>
                        <span className="mono">{e.code}</span>
                        <small className="execution-event-description">
                          {e.description}
                        </small>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="form-actions">
              <button
                disabled={!eventPage}
                onClick={() => setEventPage(eventPage - 1)}
              >
                Предыдущие события
              </button>
              <button
                disabled={events.data?.length !== 100}
                onClick={() => setEventPage(eventPage + 1)}
              >
                Следующие события
              </button>
            </div>
          </>
        ))}
      {section === "Физический план" &&
        (plan.isError ? (
          <ErrorBox error={plan.error} />
        ) : plan.data ? (
          <>
            <p>
              {plan.data.runtime} · {plan.data.strategy}
            </p>
            <p className="muted">
              Параметры SQL и пользовательские записи не отображаются.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Стадия</th>
                    <th>Стратегия</th>
                    <th>Зависимости</th>
                    <th>Передача / пакеты</th>
                    <th>Структура выхода</th>
                  </tr>
                </thead>
                <tbody>
                  {plan.data.stages.map((s) => (
                    <tr key={s.id}>
                      <td>{s.id}</td>
                      <td>{s.kind}</td>
                      <td>{s.dependencies.join(", ") || "—"}</td>
                      <td>
                        {[
                          s.data_movement ??
                            (s.kind === "duckdb"
                              ? "Локальная обработка"
                              : s.kind.includes("pushdown")
                                ? "Результат pushdown → локальная передача"
                                : "Source → локальная обработка"),
                          s.batch_strategy ??
                            `≤${plan.data.limits.batch_rows} строк / ≤${plan.data.limits.batch_bytes} bytes`,
                          s.load_mechanism,
                          s.pushdown_profile,
                          s.file_plan?.iceberg &&
                            `Iceberg · снимок ${s.file_plan.iceberg.snapshot ?? "пусто"} · схема ${s.file_plan.iceberg.schema_id} · файлов ${s.file_plan.iceberg.files}`,
                          s.file_plan?.selection &&
                            `HDFS · снимок ${s.file_plan.selection.snapshot_id.slice(0, 8)} · партиций ${s.file_plan.selection.partitions} · файлов ${s.file_plan.selection.files} · ${s.file_plan.selection.bytes.toLocaleString("ru-RU")} Б`,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </td>
                      <td>
                        {s.output_schema
                          .map((a) => a.name + ": " + a.data_type)
                          .join(", ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <h3>Ресурсный профиль</h3>
            <dl className="execution-overview">
              {Object.entries(plan.data.limits).map(([k, v]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{v}</dd>
                </div>
              ))}
            </dl>
            <p className="muted">{plan.data.snapshot_scope}</p>
          </>
        ) : (
          <p>Загрузка…</p>
        ))}
      {section === "Целевые транзакции" &&
        (targets.isError ? (
          <ErrorBox error={targets.error} />
        ) : (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Target</th>
                    <th>Состояние</th>
                    <th>Передано</th>
                    <th>Commit, затронуто</th>
                    <th>Стратегия / эффекты</th>
                    <th>Backend PID</th>
                    <th>Подтверждение</th>
                  </tr>
                </thead>
                <tbody>
                  {targets.data?.map((t) => (
                    <tr key={t.node_id}>
                      <td>{t.node_id}</td>
                      <td>
                        <Badge state={t.state} />
                      </td>
                      <td>{t.rows_transferred}</td>
                      <td>{t.rows_committed ?? "Не подтверждено"}</td>
                      <td>
                        {t.effects?.strategy ?? "transactional_commit"}
                        {t.effects?.strategy && (
                          <>
                            <br />
                            Подтверждено строк:{" "}
                            {t.effects.acknowledged_rows ?? "неизвестно"}
                            <br />
                            Объектов: {t.effects.created_objects.length} /
                            опубликовано: {t.effects.published_objects.length}
                            <br />
                            {t.effects.unknown
                              ? "Неопределённый результат"
                              : t.effects.partial
                                ? "Частичные эффекты"
                                : "Эффекты подтверждены"}
                          </>
                        )}
                      </td>
                      <td>{t.backend_pid ?? "—"}</td>
                      <td>
                        {t.verification === "engine"
                          ? "Наблюдение engine"
                          : "Сверка оператором"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <LoadPublications targets={targets.data ?? []} />
            {plan.data && <TargetList plan={plan.data} />}
          </>
        ))}
      {confirm && (
        <Dialog
          title={
            confirm === "start"
              ? "Подтвердить фактическую загрузку"
              : "Отменить запуск"
          }
          onClose={() => {
            if (!busy) setConfirm(undefined);
          }}
        >
          {confirm === "start" ? (
            <>
              {remote && (
                <section style={{ overflowWrap: "anywhere" }}>
                  <p>
                    Источник {remote.sources?.join(", ")} → {remote.cluster} ·
                    объём неизвестен
                  </p>
                  <p>Отпечаток плана · {remote.fingerprint}</p>
                  {remote.blocked && (
                    <p role="alert">
                      Экспорт и запуск заблокированы до приёмки стенда.
                    </p>
                  )}
                  <label>
                    <input
                      type="checkbox"
                      disabled={!!remote.blocked}
                      checked={!!token && consent === token}
                      onChange={(e) =>
                        setConsent(e.target.checked ? (token ?? "") : "")
                      }
                    />
                    Разрешаю передачу указанных данных в этот кластер для
                    данного запуска
                  </label>
                </section>
              )}
              <p>
                Запустить неизменяемую версию{" "}
                <strong>{record.version_number}</strong> pipeline{" "}
                <strong>{record.pipeline_name}</strong>?
              </p>
              {targets.data
                ?.filter((t) => t.effects?.loads?.length)
                .map((t) => (
                  <section key={t.node_id} aria-label={"Загрузки " + t.node_id}>
                    <h3>Загрузки и публикация · {t.node_id}</h3>
                    <div className="table-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>Label / операция</th>
                            <th>Передано</th>
                            <th>Принято сервером</th>
                            <th>Отклонено</th>
                            <th>Load status</th>
                            <th>Publication status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {t.effects?.loads?.map((load) => (
                            <tr key={load.label}>
                              <td>
                                {load.label}
                                <br />
                                {load.operation_id ?? "ID неизвестен"}
                              </td>
                              <td>{load.submitted_rows}</td>
                              <td>{load.accepted_rows ?? "неизвестно"}</td>
                              <td>{load.rejected_rows ?? "неизвестно"}</td>
                              <td>{load.load_status}</td>
                              <td>{load.publication_status}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p className="muted">
                      Label идентифицирует загрузку; он не является гарантией
                      exactly-once. Подтверждение относится к каждой операции
                      отдельно.
                    </p>
                  </section>
                ))}
              {plan.data && <TargetList plan={plan.data} />}
              <p>
                Append может создать дубликаты при повторном запуске. Несколько
                Target фиксируются независимо; возможны частичные эффекты.
                Upsert не означает безопасный повтор для любых триггеров.
              </p>
            </>
          ) : (
            <p>
              Отмена запрашивается у worker. После выдачи разрешения COMMIT
              остановку транзакции гарантировать нельзя; будет сохранён
              фактически известный результат.
            </p>
          )}
          {error !== undefined && <ErrorBox error={error} />}
          <div className="form-actions">
            <button
              className={confirm === "start" ? "primary" : "danger"}
              disabled={
                busy ||
                (confirm === "start" &&
                  !!remote &&
                  (!!remote.blocked || !token || consent !== token))
              }
              onClick={() => void operate()}
            >
              {busy
                ? "Отправка…"
                : confirm === "start"
                  ? "Подтверждаю: запустить ETL"
                  : "Запросить отмену"}
            </button>
            <button disabled={busy} onClick={() => setConfirm(undefined)}>
              Вернуться
            </button>
          </div>
        </Dialog>
      )}
    </section>
  );
}
export function LoadPublications({ targets }: { targets: Outcome[] }) {
  return (
    <>
      {targets
        .filter((t) => t.effects?.loads?.length)
        .map((t) => (
          <section key={t.node_id} aria-label={"Загрузки " + t.node_id}>
            <h3>Загрузки и публикация · {t.node_id}</h3>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Label / операция</th>
                    <th>Передано</th>
                    <th>Принято сервером</th>
                    <th>Отклонено</th>
                    <th>Load status</th>
                    <th>Publication status</th>
                  </tr>
                </thead>
                <tbody>
                  {t.effects?.loads?.map((load) => (
                    <tr key={load.label}>
                      <td>
                        {load.label}
                        <br />
                        {load.operation_id ?? "ID неизвестен"}
                      </td>
                      <td>{load.submitted_rows}</td>
                      <td>{load.accepted_rows ?? "неизвестно"}</td>
                      <td>{load.rejected_rows ?? "неизвестно"}</td>
                      <td>{load.load_status}</td>
                      <td>{load.publication_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="muted">
              Label идентифицирует загрузку; он не является гарантией
              exactly-once. Подтверждение относится к каждой операции отдельно.
            </p>
          </section>
        ))}
    </>
  );
}

function TargetList({ plan }: { plan: Plan }) {
  return (
    <div>
      <h3>Фактические назначения</h3>
      {plan.targets.map((t) => (
        <div className="execution-destination" key={t.node_id}>
          <strong>
            {t.binding.path?.map((part) => part[1]).join(" / ") ||
              [t.binding.schema, t.binding.name]
                .filter(Boolean)
                .join(" / ")}{" "}
            · {t.mode.toUpperCase()}
          </strong>
          <Destination binding={t.binding} connections={plan.connections} />
          {t.load_method && (
            <span className="muted small">
              {t.load_method} · {t.publication_strategy}
              {t.batch_strategy
                ? ` · ≤${t.batch_strategy.rows} строк / ≤${t.batch_strategy.bytes} bytes на пакет`
                : ""}
            </span>
          )}
          <span className="muted small">
            Target {t.node_id} · ревизия {t.binding.source_revision}
          </span>
        </div>
      ))}
    </div>
  );
}
