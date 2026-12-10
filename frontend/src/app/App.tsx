import {
  useEffect,
  useRef,
  useState,
  lazy,
  Suspense,
  type PointerEvent,
} from "react";
import {
  useLocation,
  useNavigate,
  useBlocker,
  Routes,
  Route,
} from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Database,
  Workflow,
  PlayCircle,
  LibraryBig,
  LayoutDashboard,
  Settings as SettingsIcon,
  Search,
  Sun,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  X,
  ChevronDown,
  ChevronUp,
  Maximize2,
  Minimize2,
  Trash2,
  PanelBottom,
  Menu,
  PlugZap,
  PanelLeft,
} from "lucide-react";
import { api, ApiError, request, type Source } from "../api/client";
import {
  queryClient,
  refreshSources,
  useSources,
  useSource,
} from "../api/queries";
import { useAppearance, remFactor } from "./appearance";
import { TooltipLayer } from "../components/TooltipLayer";
import { usePreferences, useSession } from "../stores/workspace";
import { Dialog, IconButton, Status, ErrorBox } from "../components/ui";
import { Catalog, SourceDetail } from "../features/Sources";
import { SourceForm } from "../features/SourceForm";
import { Dashboard } from "../features/Dashboard";
import { Settings } from "../features/Settings";
import { runCheck } from "../features/check";

import { MetadataExplorer } from "../features/metadata/Explorer";
import { MetadataWorkspace } from "../features/metadata/Workspace";
import { useMetadata } from "../features/metadata/store";

import {
  PipelineCatalog,
  PipelineExplorer,
} from "../features/pipelines/Management";
const PipelineDesigner = lazy(() =>
  import("../features/pipelines/Designer").then((m) => ({
    default: m.PipelineDesigner,
  })),
);
import { usePipelineUI } from "../features/pipelines/store";
import {
  ExecutionCatalog,
  ExecutionDetail,
  ExecutionExplorer,
} from "../features/execution/Workspace";
import { useExecutionUI } from "../features/execution/store";

import { ConnectorManager } from "../features/connectors/Manager";

export function App() {
  const metadata = useMetadata();
  const pipelines = usePipelineUI();
  const execution = useExecutionUI();
  const p = usePreferences();
  const session = useSession();
  const sources = useSources();
  const navigate = useNavigate();
  const location = useLocation();
  const narrow = useAppearance(p);
  const inPipelines = location.pathname.startsWith("/pipelines");
  const inExecution = location.pathname.startsWith("/execution");
  const activeRun = location.pathname.startsWith("/execution/")
    ? location.pathname.split("/")[2]
    : undefined;
  const activePipeline = location.pathname.startsWith("/pipelines/")
    ? location.pathname.split("/")[2]
    : undefined;
  const inMetadata = location.pathname === "/metadata";
  const [globalSearch, setGlobalSearch] = useState("");
  const [explorerSearch, setExplorerSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  const [editing, setEditing] = useState<string>();
  const [remove, setRemove] = useState<Source>();
  const [deleteError, setDeleteError] = useState<unknown>();
  const [deleting, setDeleting] = useState(false);
  const [pending, setPending] = useState<() => void>();
  const [pendingPipelineDiscard, setPendingPipelineDiscard] =
    useState<string>();
  const [outputFilter, setOutputFilter] = useState("all");
  const [outputMax, setOutputMax] = useState(false);
  const [workspaceMax, setWorkspaceMax] = useState(false);
  const active = location.pathname.startsWith("/sources/")
    ? location.pathname.split("/")[2]
    : undefined;
  const dirtyKey = activePipeline ? "pipeline:" + activePipeline : active;
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      currentLocation.pathname !== nextLocation.pathname &&
      !!dirtyKey &&
      !!useSession.getState().dirty[dirtyKey],
  );
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => request<{ status: string }>("/health"),
    refetchInterval: 30000,
    retry: false,
  });
  const getSource = (id: string) => sources.data?.find((s) => s.id === id);
  useEffect(() => {
    if (active) session.open(active);
  }, [active]);
  useEffect(() => {
    const prevent = (e: BeforeUnloadEvent) => {
      if (Object.values(useSession.getState().dirty).some(Boolean)) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, []);
  function guard(action: () => void) {
    if (dirtyKey && session.dirty[dirtyKey]) setPending(() => action);
    else action();
  }
  function go(path: string) {
    guard(() => {
      setEditing(undefined);
      if (narrow) p.set({ explorer: false });
      navigate(path);
    });
  }
  function open(id: string) {
    go("/sources/" + id);
  }
  function create() {
    go("/sources/new");
  }
  function edit(s: Source) {
    guard(() => {
      navigate("/sources/" + s.id);
      setEditing(s.id);
    });
  }
  function close(id: string) {
    const perform = () => {
      session.close(id);
      if (active === id) {
        setEditing(undefined);
        navigate("/sources");
      }
    };
    if (session.dirty[id]) setPending(() => perform);
    else perform();
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (
        !(e.metaKey || e.ctrlKey) ||
        (e.altKey && e.code !== "KeyN") ||
        document.querySelector("dialog[open]")
      )
        return;
      const input = (e.target as HTMLElement)?.closest(
        "input,textarea,select,[contenteditable=true]",
      );
      const k = e.key.toLowerCase();
      if (k === "s") {
        if (document.getElementById("source-form")) {
          e.preventDefault();
          (
            document.getElementById("source-form") as HTMLFormElement
          ).requestSubmit();
        }
        return;
      }
      if (input && k !== "k") return;
      if (k === "k") {
        e.preventDefault();
        searchRef.current?.focus();
        setSearchOpen(true);
      } else if ((k === "n" && e.shiftKey) || (e.altKey && e.code === "KeyN")) {
        e.preventDefault();
        create();
      } else if (k === "b") {
        e.preventDefault();
        p.set({ explorer: !p.explorer });
      } else if (k === "j") {
        e.preventDefault();
        p.set({ output: !p.output });
      } else if (k === "enter" && active && active !== "new") {
        const s = getSource(active);
        if (s) {
          e.preventDefault();
          void runCheck(s);
        }
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [active, session.dirty, p.explorer, p.output, sources.data]);
  function resize(e: PointerEvent<HTMLDivElement>, axis: "x" | "y") {
    const start = axis === "x" ? e.clientX : e.clientY;
    const panel =
      axis === "x"
        ? e.currentTarget.previousElementSibling
        : e.currentTarget.nextElementSibling;
    const measured =
      panel?.getBoundingClientRect()[axis === "x" ? "width" : "height"];
    const size = measured
      ? measured / remFactor(p.scale)
      : axis === "x"
        ? p.explorerWidth
        : p.outputHeight;
    e.currentTarget.setPointerCapture(e.pointerId);
    const target = e.currentTarget;
    const move = (event: globalThis.PointerEvent) =>
      p.set(
        axis === "x"
          ? {
              explorerWidth: Math.round(
                Math.max(
                  220,
                  Math.min(
                    420,
                    size + (event.clientX - start) / remFactor(p.scale),
                  ),
                ),
              ),
            }
          : {
              outputHeight: Math.round(
                Math.max(
                  120,
                  Math.min(
                    Math.min(
                      600,
                      window.innerHeight / remFactor(p.scale) - 180,
                    ),
                    size + (start - event.clientY) / remFactor(p.scale),
                  ),
                ),
              ),
            },
      );
    const stop = () => {
      target.removeEventListener("pointermove", move);
      target.removeEventListener("pointerup", stop);
    };
    target.addEventListener("pointermove", move);
    target.addEventListener("pointerup", stop, { once: true });
  }
  async function confirmDelete() {
    if (!remove) return;
    setDeleting(true);
    setDeleteError(undefined);
    try {
      await api.delete(remove.id);
    } catch (error) {
      if (!(error instanceof ApiError && error.code === "source_not_found")) {
        setDeleteError(error);
        setDeleting(false);
        return;
      }
    }
    const id = remove.id;
    metadata.tabs
      .filter((t) => t.source === id)
      .forEach((t) => metadata.close(t.key));
    session.forget(id);
    session.close(id);
    queryClient.removeQueries({ queryKey: ["source", id] });
    await refreshSources();
    setRemove(undefined);
    setDeleting(false);
    if (active === id) {
      setEditing(undefined);
      navigate("/sources");
    }
    session.log("info", "Конфигурация источника удалена");
  }
  const list = (sources.data ?? []).filter((s) =>
    [s.name, s.host].some((v) =>
      v.toLowerCase().includes(explorerSearch.toLowerCase()),
    ),
  );
  return (
    <div
      className="console"
      style={
        {
          "--explorer-width": `${p.explorerWidth / 16}rem`,
          "--output-height": `${p.outputHeight / 16}rem`,
        } as React.CSSProperties
      }
    >
      <TooltipLayer />
      <header className="global-header">
        <button className="brand" onClick={() => go("/")}>
          <span className="brand-icon">
            <Database size={20} />
          </span>
          <strong>
            DataFlow <span>Manager</span>
          </strong>
          <span className="brand-caption">DATAOPS CONSOLE</span>
        </button>
        <div className="global-search">
          <Search size={16} />
          <input
            ref={searchRef}
            aria-label="Быстрый поиск источников"
            placeholder="Найти источник…"
            value={globalSearch}
            onFocus={() => setSearchOpen(true)}
            onChange={(e) => setGlobalSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setSearchOpen(false);
            }}
          />
          <kbd>⌘ K</kbd>
          {searchOpen && (
            <div className="search-results">
              <div className="search-title">
                Источники
                <IconButton
                  icon={X}
                  label="Закрыть поиск"
                  onClick={() => setSearchOpen(false)}
                />
              </div>
              {(sources.data ?? [])
                .filter((s) =>
                  [s.name, s.host].some((v) =>
                    v.toLowerCase().includes(globalSearch.toLowerCase()),
                  ),
                )
                .map((s) => (
                  <button
                    key={s.id}
                    onClick={() => {
                      open(s.id);
                      setSearchOpen(false);
                      searchRef.current?.blur();
                    }}
                  >
                    <Database size={16} />
                    <span>
                      {s.name}
                      <small>{s.host}</small>
                    </span>
                  </button>
                ))}
              {sources.isError ? (
                <p>Каталог недоступен</p>
              ) : sources.isPending ? (
                <p>Загрузка…</p>
              ) : sources.data?.length === 0 ? (
                <p>Источников пока нет</p>
              ) : null}
            </div>
          )}
        </div>
        <span className="environment">LOCAL</span>
        <IconButton
          icon={p.theme === "dark" ? Sun : Moon}
          label="Переключить тему"
          onClick={() =>
            p.set({
              theme:
                document.documentElement.dataset.theme === "dark"
                  ? "light"
                  : "dark",
            })
          }
        />
        <IconButton
          icon={SettingsIcon}
          label="Настройки"
          onClick={() => go("/settings")}
        />
      </header>
      <div className="console-body">
        <nav
          className={`activity-bar ${p.expandedNav ? "expanded" : ""}`}
          aria-label="Основные разделы"
        >
          {[
            { path: "/", icon: LayoutDashboard, label: "Обзор" },
            { path: "/sources", icon: Database, label: "Источники данных" },
            { path: "/metadata", icon: LibraryBig, label: "Метаданные" },
            { path: "/pipelines", icon: Workflow, label: "Потоки данных" },
            { path: "/execution", icon: PlayCircle, label: "Выполнение" },
            { path: "/connectors", icon: PlugZap, label: "Коннекторы" },
            { path: "/settings", icon: SettingsIcon, label: "Настройки" },
          ].map(({ path, icon: Icon, label }) => (
            <button
              data-tooltip={label}
              aria-label={label}
              aria-current={
                (
                  path === "/"
                    ? location.pathname === "/"
                    : location.pathname.startsWith(path)
                )
                  ? "page"
                  : undefined
              }
              key={path}
              onClick={() => go(path)}
            >
              <Icon size={20} />
              {p.expandedNav && <span>{label}</span>}
            </button>
          ))}
          <div className="nav-spacer" />
          <IconButton
            icon={Menu}
            label="Названия разделов"
            onClick={() => p.set({ expandedNav: !p.expandedNav })}
          />
        </nav>
        {p.explorer && !workspaceMax && (
          <>
            <button
              className="explorer-backdrop"
              aria-label="Закрыть Explorer поверх workspace"
              onClick={() => p.set({ explorer: false })}
            />
            <aside className="explorer">
              {inExecution ? (
                <ExecutionExplorer />
              ) : inPipelines ? (
                <PipelineExplorer />
              ) : inMetadata ? (
                <MetadataExplorer />
              ) : (
                <>
                  <div className="panel-title">
                    <strong>ИСТОЧНИКИ</strong>
                    <div className="actions">
                      <IconButton
                        icon={Plus}
                        label="Создать источник"
                        onClick={create}
                      />
                      <IconButton
                        icon={PanelLeftClose}
                        label="Свернуть Explorer"
                        onClick={() => p.set({ explorer: false })}
                      />
                    </div>
                  </div>
                  <div className="explorer-search">
                    <Search size={14} />
                    <input
                      aria-label="Поиск Explorer"
                      placeholder="Фильтр источников…"
                      value={explorerSearch}
                      onChange={(e) => setExplorerSearch(e.target.value)}
                    />
                  </div>
                  <div className="explorer-section">
                    <ChevronDown size={14} />
                    PostgreSQL<span>{sources.data?.length ?? "—"}</span>
                  </div>
                  <div className="explorer-list">
                    {sources.isPending ? (
                      <p className="muted">Загрузка…</p>
                    ) : sources.isError ? (
                      <p className="muted">Каталог недоступен</p>
                    ) : list.length ? (
                      list.map((s) => (
                        <div
                          className={`explorer-item ${active === s.id ? "selected" : ""}`}
                          key={s.id}
                        >
                          <button
                            className="explorer-open"
                            data-tooltip={s.name + " · " + s.host}
                            onClick={() => open(s.id)}
                          >
                            <Database size={17} />
                            <span>
                              <strong>{s.name}</strong>
                              <small>
                                {s.host}:{s.port}
                              </small>
                            </span>
                          </button>
                          <details
                            className="context-menu"
                            onToggle={(e) => {
                              const details = e.currentTarget;
                              if (!details.open) return;
                              const menu = details.querySelector("div");
                              if (!menu) return;
                              const anchor = details.getBoundingClientRect();
                              const box = menu.getBoundingClientRect();
                              menu.style.left =
                                Math.max(
                                  8,
                                  Math.min(
                                    anchor.right - box.width,
                                    window.innerWidth - box.width - 8,
                                  ),
                                ) + "px";
                              menu.style.top =
                                Math.max(
                                  8,
                                  Math.min(
                                    anchor.bottom + box.height + 8 <=
                                      window.innerHeight
                                      ? anchor.bottom + 4
                                      : anchor.top - box.height - 4,
                                    window.innerHeight - box.height - 8,
                                  ),
                                ) + "px";
                            }}
                            onClick={(e) => {
                              if ((e.target as Element).closest("button"))
                                e.currentTarget.open = false;
                            }}
                          >
                            <summary aria-label={`Меню ${s.name}`}>⋯</summary>
                            <div>
                              <button onClick={() => open(s.id)}>
                                Открыть
                              </button>
                              <button onClick={() => edit(s)}>
                                Редактировать
                              </button>
                              <button onClick={() => void runCheck(s)}>
                                Connection Check
                              </button>
                              <button onClick={() => setRemove(s)}>
                                Удалить
                              </button>
                            </div>
                          </details>
                          <div className="explorer-status">
                            <Status source={s} />
                          </div>
                        </div>
                      ))
                    ) : (
                      <p className="muted">Источники не найдены</p>
                    )}
                  </div>
                  <div className="explorer-bottom">
                    <Database size={14} />
                    Конфигурации · PostgreSQL
                  </div>
                </>
              )}
            </aside>
            <div
              className="separator vertical"
              role="separator"
              aria-label="Ширина Explorer"
              aria-orientation="vertical"
              aria-valuemin={220}
              aria-valuemax={420}
              aria-valuenow={p.explorerWidth}
              tabIndex={0}
              onPointerDown={(e) => resize(e, "x")}
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                  e.preventDefault();
                  p.set({
                    explorerWidth: Math.max(
                      220,
                      Math.min(
                        420,
                        p.explorerWidth + (e.key === "ArrowLeft" ? -10 : 10),
                      ),
                    ),
                  });
                }
              }}
            />
          </>
        )}
        <main className="main-column">
          <div className="workspace-tabs">
            <button
              className={
                !active &&
                !activePipeline &&
                !activeRun &&
                (!inMetadata || !metadata.active)
                  ? "active"
                  : ""
              }
              onClick={() => {
                if (location.pathname === "/connectors") {
                  go("/connectors");
                  return;
                }
                if (inExecution) {
                  go("/execution");
                  return;
                }
                if (inMetadata) {
                  metadata.selectSnapshot(metadata.snapshot);
                  return;
                }
                if (inPipelines) {
                  go("/pipelines");
                  return;
                }
                go(
                  location.pathname === "/settings"
                    ? "/settings"
                    : location.pathname === "/"
                      ? "/"
                      : "/sources",
                );
              }}
            >
              <Database size={14} />
              {location.pathname === "/connectors"
                ? "Коннекторы"
                : inExecution
                  ? "Выполнение"
                  : inPipelines
                    ? "Потоки данных"
                    : inMetadata
                      ? "Метаданные"
                      : location.pathname === "/settings"
                        ? "Настройки"
                        : location.pathname === "/"
                          ? "Обзор"
                          : "Каталог"}
            </button>
            {execution.tabs.map((tab) => (
              <div
                key={"run:" + tab.id}
                className={`object-tab ${activeRun === tab.id ? "active" : ""}`}
              >
                <button onClick={() => go("/execution/" + tab.id)}>
                  <PlayCircle />
                  <span>
                    {tab.name} · {tab.id.slice(0, 8)}
                  </span>
                </button>
                <IconButton
                  icon={X}
                  label={"Закрыть запуск " + tab.id.slice(0, 8)}
                  onClick={() => {
                    execution.close(tab.id);
                    if (activeRun === tab.id) go("/execution");
                  }}
                />
              </div>
            ))}
            {pipelines.tabs.map((tab) => (
              <div
                key={"pipeline:" + tab.id}
                className={`object-tab ${activePipeline === tab.id ? "active" : ""}`}
              >
                <button onClick={() => go("/pipelines/" + tab.id)}>
                  <span title={tab.name}>{tab.name}</span>
                  {session.dirty["pipeline:" + tab.id] && (
                    <span aria-label="Несохранённые изменения">●</span>
                  )}
                </button>
                <IconButton
                  icon={X}
                  label={"Закрыть поток " + tab.name}
                  onClick={() => {
                    const perform = () => {
                      pipelines.close(tab.id);
                      session.mark("pipeline:" + tab.id, false);
                      if (activePipeline === tab.id) navigate("/pipelines");
                    };
                    if (session.dirty["pipeline:" + tab.id]) {
                      setPendingPipelineDiscard(tab.id);
                      setPending(() => perform);
                    } else perform();
                  }}
                />
              </div>
            ))}
            {session.tabs.map((id) => (
              <div
                className={`object-tab ${active === id ? "active" : ""}`}
                key={id}
              >
                <button onClick={() => open(id)}>
                  <Database size={13} />
                  <span>
                    {id === "new"
                      ? "Новый источник"
                      : (getSource(id)?.name ?? "Источник")}
                  </span>
                  {session.dirty[id] && (
                    <span aria-label="Несохранённые изменения">●</span>
                  )}
                </button>
                <IconButton
                  icon={X}
                  label={`Закрыть вкладку ${id === "new" ? "Новый источник" : (getSource(id)?.name ?? "Источник")}`}
                  onClick={() => close(id)}
                />
              </div>
            ))}
            {inMetadata &&
              metadata.tabs.map((tab) => (
                <div
                  className={`object-tab ${metadata.active === tab.key ? "active" : ""}`}
                  key={tab.key}
                >
                  <button onClick={() => metadata.open(tab)}>
                    <LibraryBig />
                    <span>{tab.name}</span>
                  </button>
                  <IconButton
                    icon={X}
                    label={"Закрыть объект " + tab.name}
                    onClick={() => metadata.close(tab.key)}
                  />
                </div>
              ))}
            <div className="tabs-spacer" />
            {!p.explorer && (
              <IconButton
                icon={PanelLeftOpen}
                label="Открыть Explorer"
                onClick={() => p.set({ explorer: true })}
              />
            )}
            <IconButton
              icon={workspaceMax ? Minimize2 : Maximize2}
              label="Максимизировать workspace"
              onClick={() => setWorkspaceMax(!workspaceMax)}
            />
          </div>
          <div
            className={`workspace ${outputMax && p.output && !workspaceMax ? "workspace-hidden" : ""}`}
          >
            <Routes>
              <Route
                path="/"
                element={
                  <Dashboard catalog={() => go("/sources")} create={create} />
                }
              />
              <Route
                path="/sources"
                element={
                  <Catalog
                    open={open}
                    create={create}
                    edit={edit}
                    remove={setRemove}
                  />
                }
              />
              <Route
                path="/sources/new"
                element={
                  <SourceForm
                    key="new"
                    onSaved={(s) => {
                      session.close("new");
                      session.open(s.id);
                      navigate("/sources/" + s.id);
                    }}
                    onCancel={() => close("new")}
                  />
                }
              />
              <Route
                path="/sources/:id"
                element={
                  <SourceWorkspace
                    key={active}
                    id={active ?? ""}
                    editing={editing === active}
                    edit={edit}
                    remove={setRemove}
                    saved={() => setEditing(undefined)}
                    cancel={() => guard(() => setEditing(undefined))}
                  />
                }
              />
              <Route path="/connectors" element={<ConnectorManager />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="/metadata" element={<MetadataWorkspace />} />
              <Route path="/pipelines" element={<PipelineCatalog />} />
              <Route path="/execution" element={<ExecutionCatalog />} />
              <Route path="/execution/:id" element={<ExecutionDetail />} />
              <Route
                path="/pipelines/:id"
                element={
                  <Suspense
                    fallback={<p className="page">Загрузка конструктора…</p>}
                  >
                    <PipelineDesigner />
                  </Suspense>
                }
              />
              <Route
                path="*"
                element={
                  <section className="page">
                    <h1>Страница не найдена</h1>
                    <button onClick={() => go("/")}>К обзору</button>
                  </section>
                }
              />
            </Routes>
          </div>
          {p.output && !workspaceMax && (
            <>
              <div
                className="separator horizontal"
                role="separator"
                aria-label="Высота Output Panel"
                aria-orientation="horizontal"
                aria-valuenow={p.outputHeight}
                aria-valuemin={120}
                aria-valuemax={600}
                tabIndex={0}
                onPointerDown={(e) => resize(e, "y")}
                onKeyDown={(e) => {
                  if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                    e.preventDefault();
                    p.set({
                      outputHeight: Math.max(
                        120,
                        Math.min(
                          600,
                          p.outputHeight + (e.key === "ArrowUp" ? 10 : -10),
                        ),
                      ),
                    });
                  }
                }}
              />
              <section
                className={`output-panel ${outputMax ? "maximized" : ""}`}
                aria-label="Результаты операций"
              >
                <div className="panel-title">
                  <strong>РЕЗУЛЬТАТЫ ОПЕРАЦИЙ</strong>
                  <span className="muted small">Текущая сессия</span>
                  <select
                    aria-label="Фильтр операций"
                    value={outputFilter}
                    onChange={(e) => setOutputFilter(e.target.value)}
                  >
                    <option value="all">Все операции</option>
                    <option value="error">Ошибки</option>
                    <option value="success">Успех</option>
                    <option value="info">Информация</option>
                  </select>
                  <IconButton
                    icon={Trash2}
                    label="Очистить операции"
                    onClick={session.clear}
                  />
                  <IconButton
                    icon={outputMax ? Minimize2 : Maximize2}
                    label="Максимизировать результаты"
                    onClick={() => setOutputMax(!outputMax)}
                  />
                  <IconButton
                    icon={ChevronDown}
                    label="Свернуть результаты"
                    onClick={() => p.set({ output: false })}
                  />
                </div>
                <div className="output-events" role="log" aria-live="polite">
                  {session.operations
                    .filter(
                      (o) => outputFilter === "all" || o.kind === outputFilter,
                    )
                    .map((o) => (
                      <div key={o.id} className={o.kind}>
                        <time className="mono">
                          {new Date(o.at).toLocaleTimeString("ru")}
                        </time>
                        <span>{o.text}</span>
                      </div>
                    ))}
                  {!session.operations.length && (
                    <p className="muted">
                      Результаты безопасных пользовательских операций появятся
                      здесь.
                    </p>
                  )}
                </div>
              </section>
            </>
          )}
        </main>
      </div>
      <footer className="status-bar">
        <button
          onClick={() => p.set({ explorer: !p.explorer })}
          aria-label="Переключить Explorer"
        >
          <PanelLeft size={13} />
        </button>
        <span className={`api-status ${health.isSuccess ? "success" : ""}`}>
          API{" "}
          {health.isPending
            ? "проверяется"
            : health.isSuccess
              ? "доступен"
              : "недоступен"}
        </span>
        <span className="health-note">
          /health: liveness · готовность БД не подтверждает
        </span>
        <div className="status-spacer" />
        <span>Локальный профиль</span>
        <button onClick={() => p.set({ output: !p.output })}>
          <PanelBottom size={13} />
          Результаты{" "}
          {p.output ? <ChevronDown size={12} /> : <ChevronUp size={12} />}
        </button>
        <span>v0.5.2.dev0</span>
      </footer>
      {(pending || blocker.state === "blocked") && (
        <Dialog
          title="Несохранённые изменения"
          onClose={() => {
            setPending(undefined);
            setPendingPipelineDiscard(undefined);
            if (blocker.state === "blocked") blocker.reset();
          }}
        >
          <p>Изменения формы будут потеряны. Продолжить?</p>
          <div className="form-actions">
            <button
              className="danger"
              onClick={() => {
                const action = pending;
                setPending(undefined);
                const discardId = pendingPipelineDiscard ?? activePipeline;
                if (pendingPipelineDiscard)
                  session.mark("pipeline:" + pendingPipelineDiscard, false);
                else if (dirtyKey) session.mark(dirtyKey, false);
                if (discardId) pipelines.discard(discardId);
                setPendingPipelineDiscard(undefined);
                if (action) action();
                else if (blocker.state === "blocked") blocker.proceed();
              }}
            >
              Отбросить изменения
            </button>
            <button
              onClick={() => {
                setPending(undefined);
                setPendingPipelineDiscard(undefined);
                if (blocker.state === "blocked") blocker.reset();
              }}
            >
              Продолжить редактирование
            </button>
          </div>
        </Dialog>
      )}
      {remove && (
        <Dialog
          title="Удалить конфигурацию?"
          onClose={() => {
            if (!deleting) {
              setRemove(undefined);
              setDeleteError(undefined);
            }
          }}
        >
          <p>
            Удалить источник <strong>{remove.name}</strong>?
          </p>
          <p className="muted">
            Удаляются конфигурация DataFlow Manager и все её сохранённые снимки
            метаданных. Внешняя PostgreSQL и её данные не удаляются.
          </p>
          {deleteError !== undefined && <ErrorBox error={deleteError} />}
          <div className="form-actions">
            <button
              className="danger"
              disabled={deleting}
              onClick={() => void confirmDelete()}
            >
              {deleting ? "Удаление…" : "Удалить конфигурацию"}
            </button>
            <button
              disabled={deleting}
              onClick={() => {
                setRemove(undefined);
                setDeleteError(undefined);
              }}
            >
              Отмена
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
function SourceWorkspace({
  id,
  editing,
  edit,
  remove,
  saved,
  cancel,
}: {
  id: string;
  editing: boolean;
  edit: (s: Source) => void;
  remove: (s: Source) => void;
  saved: () => void;
  cancel: () => void;
}) {
  const query = useSource(id);
  if (editing && query.data)
    return (
      <SourceForm
        key={id}
        source={query.data}
        onSaved={saved}
        onCancel={cancel}
      />
    );
  return <SourceDetail id={id} edit={edit} remove={remove} />;
}
