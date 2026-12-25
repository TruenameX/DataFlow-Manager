import { useQuery } from "@tanstack/react-query";

import { request } from "../../api/client";
import { ErrorBox } from "../../components/ui";

type Cluster = {
  cluster: string;
  endpoint: string;
  spark: string;
  protocol: number;
  revision: number;
  gateway: string;
};
type Catalog = {
  engineering?: string | null;
  profile?: { total_mib: number; slots: number };
  clusters: Cluster[];
  operations: string[];
  blocked: string;
};
type Preview = {
  incompatible_node?: string;
  operations: string[];
  sources: string[];
  target: string;
  fingerprint: string;
  version: number;
};
const url = "/api/v1/execution/backends";
const blocked =
  "Передача и запуск Spark заблокированы. Ожидается приёмка двух рабочих хостов и проверка квот.";
function useCatalog() {
  return useQuery({
    queryKey: ["execution-backends"],
    queryFn: async () => {
      const data = await request<Catalog>(url);
      if (!Array.isArray(data?.clusters) || !Array.isArray(data.operations))
        throw new Error("backend_profile_unavailable");
      return data;
    },
    retry: false,
  });
}
function Gateway({ profile }: { profile: Cluster }) {
  const probe = useQuery({
    queryKey: ["gateway-check", profile],
    queryFn: () =>
      request<{ checked_at: number }>(url + "/check", "POST", {
        cluster: profile.cluster,
      }),
    enabled: false,
    retry: false,
  });
  return (
    <section style={{ overflowWrap: "anywhere" }}>
      <h3>
        {profile.cluster} · Spark {profile.spark}
      </h3>
      <p>
        {profile.endpoint} · Gateway {profile.gateway} · Протокол{" "}
        {profile.protocol} · Ревизия {profile.revision}
      </p>
      <button disabled={probe.isFetching} onClick={() => void probe.refetch()}>
        Проверить mTLS
      </button>
      <div role="status">
        {probe.isFetching ? (
          "Проверка…"
        ) : probe.isError ? (
          <ErrorBox error={probe.error} />
        ) : probe.data ? (
          "Шлюз подтвердил профиль · " +
          new Date(probe.data.checked_at * 1000).toLocaleString()
        ) : (
          "Не проверено"
        )}
      </div>
    </section>
  );
}
export function Backends() {
  const catalog = useCatalog();
  return (
    <>
      <h2>Вычислительные движки</h2>
      <p>Локальный · DuckDB / Arrow · по умолчанию</p>
      <p>Apache Spark · профили задаёт оператор. {catalog.data?.engineering ? "Изолированный стенд · только согласованный план. Внешний запуск закрыт." : blocked}</p>
      {catalog.isError ? (
        <ErrorBox error={catalog.error} />
      ) : (
        catalog.data && (
          <>
            {catalog.data.profile && (
              <p>
                Предварительный бюджет · {catalog.data.profile.total_mib} МиБ ·
                слотов {catalog.data.profile.slots} · расход не измерен
              </p>
            )}
            <p className="muted">
              Операции планировщика · {catalog.data.operations.join(" · ")}
            </p>
            <p>
              PostgreSQL или локальный Parquet → Spark → PostgreSQL (append)
            </p>
            {catalog.data.clusters.length === 0
              ? "Нет зарегистрированных шлюзов"
              : catalog.data.clusters.map((c) => (
                  <Gateway key={c.cluster} profile={c} />
                ))}
          </>
        )
      )}
    </>
  );
}
export function BackendChoice({
  cluster,
  select,
  pipeline,
  version,
}: {
  cluster: string;
  select: (v: string) => void;
  pipeline: string;
  version?: number;
}) {
  const catalog = useCatalog();
  const plan = useQuery({
    queryKey: ["spark-preview", pipeline, version, cluster],
    queryFn: () =>
      request<Preview>(url + "/preview", "POST", {
        pipeline_id: pipeline,
        version,
        cluster,
      }),
    enabled: !!cluster && !!version,
    retry: false,
  });
  return (
    <div style={{ overflowWrap: "anywhere" }}>
      <label>
        Движок исполнения
        <select
          style={{ maxWidth: "100%" }}
          value={cluster}
          onChange={(e) => select(e.target.value)}
        >
          <option value="">Локальный · DuckDB / Auto</option>
          {!catalog.data?.clusters.length && (
            <option disabled value="unconfigured">
              Apache Spark · нет доступных профилей
            </option>
          )}
          {catalog.data?.clusters.map((c) => (
            <option key={c.cluster} value={c.cluster}>
              Apache Spark · {c.cluster} · {catalog.data?.engineering === c.cluster ? "изолированный стенд" : "только план"}
            </option>
          ))}
        </select>
      </label>
      {catalog.isError && <p>Профили Spark недоступны</p>}
      {cluster && (
        <section aria-live="polite">
          <p>{catalog.data?.engineering === cluster ? "Тестовый кластер. Передача данных требует отдельного подтверждения." : blocked}</p>
          {plan.data?.incompatible_node ? (
            <p role="alert">
              Несовместимый узел · {plan.data.incompatible_node}
            </p>
          ) : plan.isError ? (
            <ErrorBox error={plan.error} />
          ) : (
            plan.data && (
              <>
                <strong>План v1 · Pipeline v{plan.data.version}</strong>
                <p>{plan.data.operations.join(" → ")}</p>
                <p>
                  Источник · {plan.data.sources.join(", ")} → {cluster} →{" "}
                  {plan.data.target} · append
                </p>
                <p>
                  Объём неизвестен. Строки не переданы. Разрешение Target не
                  разрешает экспорт.
                </p>
                <code>{plan.data.fingerprint}</code>
              </>
            )
          )}
        </section>
      )}
    </div>
  );
}

const counters = {
  stages: "Стадии",
  tasks: "Задачи",
  executors: "Исполнители",
  input_rows: "Вход, строк",
  output_rows: "Выход, строк",
  input_bytes: "Вход, Б",
  output_bytes: "Выход, Б",
  shuffle_read: "Shuffle чтение, Б",
  shuffle_write: "Shuffle запись, Б",
  spill: "Spill, Б",
  elapsed_ms: "Время, мс",
};
export type RemoteObservation = Partial<
  Record<keyof typeof counters, string | null>
> & {
  cluster: string;
  operation: string;
  fingerprint?: string;
  sources?: string[];
  blocked?: string;
  stage_id?:string; task_id?:string; executor_id?:string;
  application_id?: string | null;
  spark_job_id?: string | null;
  job_id?: string | null;
  state: string;
  updated?: number | null;
  revision?: number;
  freshness?: "current" | "stale" | "unknown";
  delivery_cancelled?: boolean;
  delivery?: string;
  verification?: string;
  cleanup?: string;
};
export function RemoteMonitor({ job }: { job: RemoteObservation }) {
  const stamp = job.updated ? job.updated * 1000 : undefined;
  const fresh =
    stamp &&
    Date.now() >= stamp &&
    Date.now() - stamp <= 15000 &&
    job.freshness === "current";
  return (
    <section
      style={{ overflowWrap: "anywhere" }}
      aria-label="Состояние задания Spark"
    >
      <h3>Apache Spark · {job.cluster} · план v1</h3>
      <p>
        Операция {job.operation} · Application {job.application_id ?? "—"} · Job{" "}
        {job.job_id ?? "—"} · Spark Job {job.spark_job_id ?? "—"}
      </p>
      <p>Stage {job.stage_id??"—"} · Task {job.task_id??"—"} · Executor {job.executor_id??"—"}</p>
      <p role="status">
        {job.state} ·{" "}
        {stamp ? new Date(stamp).toLocaleString() : "Нет подтверждения"} ·{" "}
        {fresh
          ? "Подтверждено"
          : stamp
            ? "Сведения устарели"
            : "Метрики недоступны"}
      </p>
      <p>
        Доставка · {job.delivery_cancelled ? "Отменена" : (job.delivery ?? "—")}{" "}
        · Проверка результата · {job.verification ?? "—"} · Очистка ·{" "}
        {job.cleanup ?? "—"}
      </p>
      <dl
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)",
        }}
      >
        {Object.entries(counters).map(([key, title]) => (
          <div key={key}>
            <dt>{title}</dt>
            <dd>{job[key as keyof typeof counters] ?? "—"}</dd>
          </div>
        ))}
      </dl>
      <p>
        Статус вычисления не подтверждает запись в Target. Проверьте результаты
        назначения.
      </p>
    </section>
  );
}
