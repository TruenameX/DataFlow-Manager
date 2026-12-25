import { BackendChoice } from "./Backends";
import { isStorage, storageReady, type Profile } from "../connectors/storage";
import { request } from "../../api/client";
import type { Connection } from "../connectors/Manager";
import { useState, useRef, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog, ErrorBox } from "../../components/ui";
import { useSources } from "../../api/queries";
import { useSession } from "../../stores/workspace";
import { pipelineApi } from "../pipelines/api";
import type { Binding } from "../pipelines/types";
import { executionApi, type ConnectionDescriptor } from "./api";

export function PrepareRun({ pipelineId }: { pipelineId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Подготовить запуск</button>
      {open && (
        <Preparation pipelineId={pipelineId} close={() => setOpen(false)} />
      )}
    </>
  );
}
function Preparation({
  pipelineId,
  close,
}: {
  pipelineId: string;
  close: () => void;
}) {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const navigate = useNavigate();
  const client = useQueryClient();
  const sources = useSources();
  const [cluster, setCluster] = useState("");
  const [selected, setSelected] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [grant, setGrant] = useState<{
    binding: Binding;
    mode: string;
    modes: string[];
  }>();
  const versions = useQuery({
    queryKey: ["pipeline-versions", pipelineId],
    queryFn: () => pipelineApi.versions(pipelineId),
    retry: false,
  });
  const version =
    selected ?? versions.data?.[0]?.number ?? versions.data?.[0]?.version;
  const frozen = useQuery({
    queryKey: ["execution-version", pipelineId, version],
    queryFn: () => pipelineApi.version(pipelineId, version!),
    enabled: version !== undefined,
    retry: false,
  });
  const permissions = useQuery({
    queryKey: ["execution-permissions"],
    queryFn: executionApi.permissions,
    retry: false,
  });
  const ids = (frozen.data?.definition?.nodes ?? [])
    .map((n) => (n.config.binding as Binding | undefined)?.connector_id ?? "")
    .filter(isStorage);
  const profiles = useQuery({
    queryKey: ["connectors"],
    queryFn: () => request<Profile[]>("/api/v1/connectors"),
    enabled: !!ids.length,
    retry: false,
  });
  const generic = useQuery({
    queryKey: ["connections"],
    queryFn: () => request<Connection[]>("/api/v1/connections"),
    enabled: !!frozen.data?.definition?.nodes.some(
      (n) => (n.config.binding as Binding | undefined)?.format_version === 2,
    ),
    retry: false,
  });
  function current(binding: Binding) {
    const revision =
      binding.format_version === 2
        ? matchingConnection(binding, generic.data)?.revision
        : sources.data?.find((s) => s.id === binding.source_id)?.updated_at;
    return !!revision && sameRevision(revision, binding.source_revision);
  }
  const storageBlocked = ids.some((id) => !storageReady(id, profiles.data));
  const blocked =
    storageBlocked ||
    frozen.data?.definition?.nodes.some(
      (n) =>
        (n.config.binding as Binding | undefined)?.connector_id === "teradata",
    );
  const targets = (frozen.data?.definition?.nodes ?? []).filter(
    (n) => n.type === "Target",
  );
  return (
    <Dialog
      title={grant ? "Разрешить назначение" : "Подготовка сохранённой версии"}
      onClose={() => {
        if (!busy) {
          if (grant) setGrant(undefined);
          else close();
        }
      }}
    >
      {grant ? (
        <>
          <p>
            Разрешить запись <strong>{grant.mode.toUpperCase()}</strong> в{" "}
            <strong>
              {grant.binding.path?.map((p) => p[1]).join(" / ") ??
                `${grant.binding.schema}.${grant.binding.name}`}
            </strong>
            ?
          </p>
          <Destination binding={grant.binding} />
          <p>
            Разрешённые режимы после сохранения:{" "}
            <strong>
              {grant.modes.map((m) => m.toUpperCase()).join(", ")}
            </strong>
            . Ранее выбранные режимы этой ревизии сохраняются.
          </p>
          <p className="muted">
            Разрешение закрепляется за текущей ревизией подключения. Запись
            начнётся только после отдельного подтверждения запуска.
          </p>
          <div className="form-actions">
            <button
              className="primary"
              disabled={busy || blocked || !current(grant.binding)}
              onClick={() =>
                void (async () => {
                  setBusy(true);
                  setError(undefined);
                  try {
                    await executionApi.grant(grant.binding, grant.modes);
                    await client.invalidateQueries({
                      queryKey: ["execution-permissions"],
                    });
                    if (mounted.current) setGrant(undefined);
                    useSession
                      .getState()
                      .log("info", "Разрешение назначения ETL сохранено");
                  } catch (e) {
                    if (mounted.current) setError(e);
                  } finally {
                    if (mounted.current) setBusy(false);
                  }
                })()
              }
            >
              {isStorage(grant.binding.connector_id)
                ? "Разрешить создание файлов"
                : "Разрешить запись в эту таблицу"}
            </button>
            <button disabled={busy} onClick={() => setGrant(undefined)}>
              Отмена
            </button>
          </div>
        </>
      ) : (
        <>
          <p className="muted">
            Подготовка проверяет структуру и права. Она не читает
            пользовательские записи и не запускает загрузку.
          </p>
          <BackendChoice
            cluster={cluster}
            select={setCluster}
            pipeline={pipelineId}
            version={version}
          />
          {versions.isError ? (
            <ErrorBox error={versions.error} />
          ) : versions.isPending ? (
            <p>Загрузка версий…</p>
          ) : !versions.data?.length ? (
            <p>
              Сначала сохраните неизменяемую версию в разделе «Версии»
              конструктора.
            </p>
          ) : (
            <>
              <label>
                Сохранённая версия
                <select
                  aria-label="Версия для исполнения"
                  value={version}
                  onChange={(e) => {
                    setSelected(Number(e.target.value));
                    setError(undefined);
                  }}
                >
                  {versions.data.map((v) => (
                    <option
                      key={v.number ?? v.version}
                      value={v.number ?? v.version}
                    >
                      Версия {v.number ?? v.version}
                    </option>
                  ))}
                </select>
              </label>
              {frozen.isError && <ErrorBox error={frozen.error} />}
              <h3>Назначения и разрешения</h3>
              {blocked && (
                <p role="alert">
                  {storageBlocked
                    ? "Профиль хранилища недоступен для ETL."
                    : "Teradata недоступна для ETL."}
                </p>
              )}
              {!blocked &&
                targets.map((target) => {
                  const b = target.config.binding as Binding;
                  const mode = String(target.config.mode);
                  const allowed =
                    current(b) &&
                    permissions.data?.some(
                      (p) =>
                        p.source_id === b.source_id &&
                        p.source_revision === b.source_revision &&
                        p.schema === (b.dataset_id ? "" : b.schema) &&
                        p.name === (b.dataset_id ?? b.name) &&
                        p.modes.includes(mode),
                    );
                  return (
                    <div key={target.id} className="execution-destination">
                      <strong>
                        {b.path?.map((p) => p[1]).join(" / ") ??
                          `${b.schema}.${b.name}`}{" "}
                        · {mode.toUpperCase()}
                      </strong>
                      <Destination binding={b} />
                      {allowed ? (
                        <span className="badge success">Запись разрешена</span>
                      ) : (
                        <button
                          disabled={busy || !current(b)}
                          onClick={() =>
                            setGrant({
                              binding: b,
                              mode,
                              modes: [
                                ...new Set([
                                  ...(permissions.data?.find(
                                    (p) =>
                                      p.source_id === b.source_id &&
                                      p.source_revision === b.source_revision &&
                                      p.schema ===
                                        (b.dataset_id ? "" : b.schema) &&
                                      p.name === (b.dataset_id ?? b.name),
                                  )?.modes ?? []),
                                  mode,
                                ]),
                              ],
                            })
                          }
                        >
                          Разрешить назначение…
                        </button>
                      )}
                    </div>
                  );
                })}
              {permissions.isError && <ErrorBox error={permissions.error} />}
              <div className="form-actions">
                <button
                  className="primary"
                  disabled={
                    blocked ||
                    busy ||
                    !version ||
                    frozen.isPending ||
                    !targets.length
                  }
                  onClick={() =>
                    void (async () => {
                      setBusy(true);
                      setError(undefined);
                      try {
                        const run = cluster
                          ? await executionApi.prepareSpark(
                              pipelineId,
                              version!,
                              cluster,
                            )
                          : await executionApi.prepare(pipelineId, version!);
                        useSession
                          .getState()
                          .log("info", "Запрошена подготовка ETL · " + run.id);
                        if (mounted.current) {
                          navigate("/execution/" + run.id);
                          close();
                        }
                      } catch (e) {
                        if (mounted.current) setError(e);
                      } finally {
                        if (mounted.current) setBusy(false);
                      }
                    })()
                  }
                >
                  {busy
                    ? "Подготовка…"
                    : cluster
                      ? "Подготовить без экспорта"
                      : "Проверить готовность"}
                </button>
                <button disabled={busy} onClick={close}>
                  Закрыть
                </button>
              </div>
            </>
          )}
        </>
      )}
      {error !== undefined && <ErrorBox error={error} />}
    </Dialog>
  );
}
export function Destination({
  binding,
  connections,
}: {
  binding: Binding;
  connections?: Record<string, ConnectionDescriptor>;
}) {
  const sources = useSources();
  const source =
    binding.format_version === 2
      ? undefined
      : sources.data?.find((s) => s.id === binding.source_id);
  const generic = useQuery({
    queryKey: ["connections"],
    queryFn: () => request<Connection[]>("/api/v1/connections"),
    enabled: binding.format_version === 2,
    retry: false,
  });
  const currentGeneric =
    binding.format_version === 2
      ? matchingConnection(binding, generic.data)
      : undefined;
  const revision = currentGeneric?.revision ?? source?.updated_at;
  const descriptor = connections?.[binding.source_id] ?? source;
  return (
    <p className="mono small execution-path">
      {descriptor
        ? "connector_id" in descriptor && descriptor.connector_id
          ? `${descriptor.name} · ${descriptor.connector_id} · ${JSON.stringify(descriptor.configuration)}`
          : `${descriptor.name} · ${descriptor.host}:${descriptor.port} / ${descriptor.database}`
        : currentGeneric
          ? `${currentGeneric.name} · ${currentGeneric.connector_id} · ${JSON.stringify(currentGeneric.configuration)}`
          : "Подключение недоступно"}
      {revision && !sameRevision(revision, binding.source_revision) && (
        <strong className="error-text"> · Ревизия изменилась</strong>
      )}
    </p>
  );
}
function matchingConnection(binding: Binding, connections?: Connection[]) {
  return connections?.find(
    (c) =>
      c.source_id === binding.source_id &&
      c.connector_id === binding.connector_id,
  );
}
function sameRevision(a: string, b: string) {
  const normalize = (value: string) =>
    value
      .replace("+00:00", "Z")
      .replace(
        /(?:\.(\d{1,6}))?Z$/,
        (_, fraction = "") => "." + fraction.padEnd(6, "0") + "Z",
      );
  return normalize(a) === normalize(b);
}
