import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
} from "react";
import { useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  ReactFlowProvider,
  useReactFlow,
  useUpdateNodeInternals,
  type Node,
  type NodeProps,
  type NodeChangeset,
  type EdgeChangeset,
  type Connection,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { pipelineApi, downloadPipeline } from "./api";
import {
  fallbackRegistry,
  id,
  type Definition,
  type GraphNode,
  type Layout,
  type Pipeline,
  type Validation,
  type RegistryNode,
  type Attribute,
} from "./types";
import { usePipelineUI, type DraftBuffer } from "./store";
import { useSession } from "../../stores/workspace";

import { ErrorBox } from "../../components/ui";
import { Inspector } from "./Inspector";
import { Versions } from "./Versions";
import {
  canConnect,
  autoLayout,
  duplicateSelection,
  removeSelection,
  reconcileClonedAttributes,
  pruneLayout,
} from "./graph";
import { refreshPipelines } from "./Management";
import { PrepareRun } from "../execution/Prepare";
interface CanvasData extends Record<string, unknown> {
  node: GraphNode;
  registry: RegistryNode;
  errors: number;
  columns: Attribute[];
}
const attributePlural = new Intl.PluralRules("ru");
function hiddenAttributes(count: number) {
  const form = attributePlural.select(count);
  const noun =
    form === "one" ? "атрибут" : form === "few" ? "атрибута" : "атрибутов";
  return `+${count} ${noun}`;
}

export function CanvasNode({
  id,
  data,
  selected,
}: NodeProps<Node<CanvasData>>) {
  const { inputs, outputs } = data.registry;
  const title = data.node.label || data.node.type;
  const updateNodeInternals = useUpdateNodeInternals();
  // Handles can move even if the total height stays unchanged.
  useLayoutEffect(() => {
    updateNodeInternals(id);
  }, [id, title, inputs, outputs, updateNodeInternals]);
  return (
    <div
      className={`pipeline-node ${selected ? "selected" : ""} ${data.errors ? "invalid" : ""}`}
    >
      <div className="pipeline-node-heading">
        <strong>{title}</strong>
        <small>{data.node.type}</small>
      </div>
      <div className="pipeline-node-ports">
        {Array.from(
          { length: Math.max(inputs.length, outputs.length) },
          (_, i) => (
            <div className="pipeline-port-label" key={i}>
              {inputs[i] && (
                <>
                  <Handle
                    type="target"
                    position={Position.Left}
                    id={inputs[i]}
                  />
                  <span>{inputs[i]}</span>
                </>
              )}
              {outputs[i] && (
                <Handle
                  type="source"
                  position={Position.Right}
                  id={outputs[i]}
                />
              )}
            </div>
          ),
        )}
      </div>
      <div className="pipeline-node-columns">
        {data.columns.slice(0, 3).map((a) => (
          <div key={a.id}>
            <span>{a.name}</span>
            <small>{a.data_type}</small>
          </div>
        ))}
        {!data.columns.length && <small>Настройте компонент</small>}
        {data.columns.length > 3 && (
          <small>{hiddenAttributes(data.columns.length - 3)}</small>
        )}
      </div>
      {data.errors > 0 && (
        <span className="badge error">{data.errors} ошибок</span>
      )}
    </div>
  );
}
const canvasTypes = { pipeline: CanvasNode };
export function PipelineDesigner() {
  const { id: pipeId } = useParams();
  return (
    <ReactFlowProvider key={pipeId}>
      <Designer id={pipeId!} />
    </ReactFlowProvider>
  );
}
function Designer({ id: pipeId }: { id: string }) {
  const queryClient = useQueryClient();
  const q = useQuery({
    queryKey: ["pipeline", pipeId],
    queryFn: () => pipelineApi.get(pipeId),
    retry: false,
  });
  const registryQ = useQuery({
    queryKey: ["pipeline-registry"],
    queryFn: pipelineApi.registry,
    retry: false,
  });
  const registry = registryQ.data ?? fallbackRegistry;
  const flow = useReactFlow();
  const [draft, setDraft] = useState<DraftBuffer>();
  const [saved, setSaved] = useState<Pipeline>();
  const [validation, setValidation] = useState<Validation>();
  const [selected, setSelected] = useState<string[]>([]);
  const [selectedEdges, setSelectedEdges] = useState<string[]>([]);
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [history, setHistory] = useState(false);
  const [showIssues, setShowIssues] = useState(false);
  const [inspector, setInspector] = useState(true);
  const [palette, setPalette] = useState(true);
  const [width, setWidthState] = useState(() => {
    try {
      const n = Number(
        localStorage.getItem("dataflow-pipeline-inspector-width"),
      );
      return Number.isFinite(n) && n >= 260 && n <= 720 ? n : 360;
    } catch {
      return 360;
    }
  });
  const setWidth = (n: number) => {
    setWidthState(n);
    try {
      localStorage.setItem("dataflow-pipeline-inspector-width", String(n));
    } catch {}
  };
  const [max, setMax] = useState(false);
  const [context, setContext] = useState<{ x: number; y: number }>();
  const undo = useRef<DraftBuffer[]>([]);
  const redo = useRef<DraftBuffer[]>([]);
  const copy = useRef<
    { definition: Definition; layout: Layout; selected: string[] } | undefined
  >(undefined);
  const mounted = useRef(true);
  const busyRef = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const current = useRef(draft);
  current.current = draft;
  const validationGeneration = useRef(0);
  const container = useRef<HTMLDivElement>(null);
  const mark = (v: boolean) =>
    useSession.getState().mark("pipeline:" + pipeId, v);
  useEffect(() => {
    if (!q.data) return;
    const data = q.data;
    setSaved(data);
    const buffer = usePipelineUI.getState().buffers[pipeId];
    setDraft(
      buffer ?? {
        name: data.name,
        description: data.description,
        revision: data.revision,
        definition: data.definition,
        layout: data.layout,
      },
    );
    setValidation(data.validation);
    usePipelineUI.getState().open(pipeId, data.name);
  }, [q.data, pipeId]);
  useEffect(() => {
    if (!draft || !saved) return;
    const dirty =
      JSON.stringify(draft) !==
      JSON.stringify({
        name: saved.name,
        description: saved.description,
        revision: saved.revision,
        definition: saved.definition,
        layout: saved.layout,
      });
    mark(dirty);
    usePipelineUI.getState().buffer(pipeId, draft);
  }, [draft, saved]);
  useEffect(() => {
    if (!draft) return;
    const generation = ++validationGeneration.current;
    const timer = setTimeout(() => {
      void pipelineApi
        .validate(pipeId, draft.definition)
        .then((v) => {
          if (generation === validationGeneration.current) setValidation(v);
        })
        .catch((e) => {
          if (generation === validationGeneration.current) setError(e);
        });
    }, 450);
    return () => {
      clearTimeout(timer);
      validationGeneration.current++;
    };
  }, [draft?.definition, pipeId]);
  const change = useCallback((next: DraftBuffer, record = true) => {
    if (busyRef.current || !mounted.current) return;
    if (current.current && record) {
      undo.current = [...undo.current, current.current].slice(-100);
      redo.current = [];
    }
    setDraft(next);
  }, []);
  function accept(p: Pipeline) {
    const next: DraftBuffer = {
      name: p.name,
      description: p.description,
      revision: p.revision,
      definition: p.definition,
      layout: p.layout,
    };
    // Update the session buffer before cache observers can read the fresh revision.
    usePipelineUI.getState().buffer(pipeId, next);
    current.current = next;
    setSaved(p);
    setDraft(next);
    setValidation(p.validation);
    queryClient.setQueryData(["pipeline", pipeId], p);
    usePipelineUI.getState().open(pipeId, p.name);
    mark(false);
    void refreshPipelines();
  }
  async function save(publishVersion = false) {
    const d = current.current;
    if (!d || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(undefined);
    try {
      let p = await pipelineApi.save(pipeId, {
        expected_revision: d.revision,
        name: d.name,
        description: d.description,
        definition: d.definition,
        layout: pruneLayout(d.layout, d.definition),
      });
      if (!mounted.current) return;
      if (publishVersion) {
        await pipelineApi.publish(pipeId, p.revision);
        if (!mounted.current) return;
        p = await pipelineApi.get(pipeId);
        if (!mounted.current) return;
      }
      accept(p);
      useSession
        .getState()
        .log(
          "success",
          publishVersion
            ? "Неизменяемая версия потока сохранена"
            : "Черновик потока сохранён",
        );
      return p;
    } catch (e) {
      if (mounted.current) {
        setError(e);
        useSession
          .getState()
          .log(
            "error",
            "Не удалось сохранить поток. Изменения сохранены в текущем рабочем пространстве.",
          );
      }
    } finally {
      busyRef.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  function add(type: string, position?: { x: number; y: number }) {
    if (!draft || busyRef.current) return;
    const r = registry.find((r) => r.type === type);
    if (!r) return;
    const node: GraphNode = {
      id: id(),
      type: r.type,
      label: r.label,
      config: structuredClone(r.defaults),
    };
    change({
      ...draft,
      definition: {
        ...draft.definition,
        nodes: [...draft.definition.nodes, node],
      },
      layout: {
        ...draft.layout,
        nodes: {
          ...draft.layout.nodes,
          [node.id]: position ?? {
            x: 80 + draft.definition.nodes.length * 32,
            y: 80 + draft.definition.nodes.length * 32,
          },
        },
      },
    });
    setSelected([node.id]);
    setInspector(true);
  }
  function remove() {
    if (!draft || busyRef.current) return;
    const d = removeSelection(draft.definition, selected, selectedEdges);
    change({ ...draft, definition: d, layout: pruneLayout(draft.layout, d) });
    setSelected([]);
  }
  async function duplicate() {
    if (!draft || busyRef.current) return;
    const out = duplicateSelection(draft.definition, draft.layout, selected);
    try {
      const original = await pipelineApi.validate(pipeId, draft.definition);
      const derived = await pipelineApi.validate(pipeId, out.definition);
      const oldIds = draft.definition.nodes
        .filter((n) => selected.includes(n.id))
        .map((n) => n.id);
      const reconciled = reconcileClonedAttributes(
        out.definition,
        original,
        derived,
        new Map(oldIds.map((old, i) => [old, out.selected[i]])),
      );
      if (current.current !== draft) return;
      change({ ...draft, definition: reconciled, layout: out.layout });
      setSelected(out.selected);
    } catch (e) {
      setError(e);
    }
  }
  async function paste() {
    if (!draft || !copy.current || busyRef.current) return;
    const copied = copy.current;
    const out = duplicateSelection(
      copied.definition,
      copied.layout,
      copied.selected,
    );
    const candidate: DraftBuffer = {
      ...draft,
      definition: {
        ...draft.definition,
        nodes: [
          ...draft.definition.nodes,
          ...out.definition.nodes.filter((n) => out.selected.includes(n.id)),
        ],
        edges: [
          ...draft.definition.edges,
          ...out.definition.edges.filter(
            (e) =>
              out.selected.includes(e.source) &&
              out.selected.includes(e.target),
          ),
        ],
      },
      layout: {
        ...draft.layout,
        nodes: {
          ...draft.layout.nodes,
          ...Object.fromEntries(
            Object.entries(out.layout.nodes).filter(([key]) =>
              out.selected.includes(key),
            ),
          ),
        },
      },
    };
    try {
      const original = await pipelineApi.validate(pipeId, copied.definition);
      const derived = await pipelineApi.validate(pipeId, candidate.definition);
      const oldIds = copied.definition.nodes
        .filter((n) => copied.selected.includes(n.id))
        .map((n) => n.id);
      candidate.definition = reconcileClonedAttributes(
        candidate.definition,
        original,
        derived,
        new Map(oldIds.map((old, i) => [old, out.selected[i]])),
      );
      if (current.current !== draft) return;
      change(candidate);
    } catch (e) {
      setError(e);
      return;
    }
    setSelected(out.selected);
  }
  function undoRedo(reverse = false) {
    const from = reverse ? redo : undo;
    const to = reverse ? undo : redo;
    const value = from.current.pop();
    if (value && current.current) {
      to.current.push(current.current);
      setDraft(value);
    }
  }
  useEffect(() => {
    function keyboard(e: KeyboardEvent) {
      if (document.querySelector("dialog[open]") || busyRef.current) return;
      if (e.key === "Escape") setContext(undefined);
      const input = (e.target as HTMLElement)?.closest(
        "input,textarea,select,[contenteditable=true]",
      );
      if (e.metaKey || e.ctrlKey) {
        const k = e.key.toLowerCase();
        if (k === "s") {
          e.preventDefault();
          void save();
        }
        if (input) return;
        if (k === "z") {
          e.preventDefault();
          undoRedo(e.shiftKey);
        }
        if (k === "y") {
          e.preventDefault();
          undoRedo(true);
        }
        if (k === "d") {
          e.preventDefault();
          duplicate();
        }
        if (k === "c" && draft) {
          e.preventDefault();
          copy.current = {
            definition: draft.definition,
            layout: draft.layout,
            selected,
          };
        }
        if (k === "v") {
          e.preventDefault();
          paste();
        }
      } else if (!input && ["Delete", "Backspace"].includes(e.key)) {
        e.preventDefault();
        remove();
      }
    }
    window.addEventListener("keydown", keyboard);
    return () => window.removeEventListener("keydown", keyboard);
  }, [draft, selected, selectedEdges]);
  const nodes = useMemo<Node<CanvasData>[]>(
    () =>
      (draft?.definition.nodes ?? []).map((n) => ({
        id: n.id,
        type: "pipeline",
        position: draft!.layout.nodes[n.id] ?? { x: 0, y: 0 },
        selected: selected.includes(n.id),
        data: {
          node: n,
          registry:
            registry.find((r) => r.type === n.type) ?? fallbackRegistry[0],
          errors:
            validation?.issues.filter(
              (i) => i.node_id === n.id && i.severity === "ERROR",
            ).length ?? 0,
          columns: validation?.schemas[n.id] ?? [],
        },
      })),
    [
      draft?.definition.nodes,
      draft?.layout.nodes,
      selected,
      registry,
      validation,
    ],
  );
  const edges = useMemo(
    () =>
      (draft?.definition.edges ?? []).map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        sourceHandle: e.source_port,
        targetHandle: e.target_port,
        selected: selectedEdges.includes(e.id),
      })),
    [draft?.definition.edges, selectedEdges],
  );
  const selectionChanged = useCallback(
    ({
      nodes,
      edges,
    }: {
      nodes: { id: string }[];
      edges: { id: string }[];
    }) => {
      const same = (a: string[], b: string[]) =>
        a.length === b.length && a.every((id, i) => id === b[i]);
      const nextNodes = nodes.map((n) => n.id),
        nextEdges = edges.map((e) => e.id);
      setSelected((previous) =>
        same(previous, nextNodes) ? previous : nextNodes,
      );
      setSelectedEdges((previous) =>
        same(previous, nextEdges) ? previous : nextEdges,
      );
    },
    [],
  );
  if (q.isLoading || !draft || !saved)
    return q.error ? (
      <ErrorBox error={q.error} />
    ) : (
      <p className="page">Загрузка потока…</p>
    );
  const active = draft.definition.nodes.find((n) => n.id === selected[0]);
  const inputs = active
    ? draft.definition.edges
        .filter((e) => e.target === active.id)
        .flatMap((e) =>
          (validation?.schemas[e.source] ?? []).map((a) => ({
            ...a,
            input_port: e.target_port,
          })),
        )
    : [];
  const connect = (c: Connection) => {
    if (busyRef.current) return;
    if (
      !c.source ||
      !c.target ||
      !canConnect(
        draft.definition,
        c.source,
        c.sourceHandle ?? "out",
        c.target,
        c.targetHandle ?? "in",
        registry,
      )
    ) {
      useSession
        .getState()
        .log(
          "error",
          "Связь отклонена: проверьте порты, занятые входы и отсутствие циклов.",
        );
      return;
    }
    change({
      ...draft,
      definition: {
        ...draft.definition,
        edges: [
          ...draft.definition.edges,
          {
            id: id(),
            source: c.source,
            target: c.target,
            source_port: c.sourceHandle ?? "out",
            target_port: c.targetHandle ?? "in",
          },
        ],
      },
    });
  };
  const onNodesChange = (changeset: NodeChangeset<Node<CanvasData>>) => {
    const changes = changeset.toArray();
    const updated = changeset.applyTo(nodes);
    if (changes.some((c) => c.type === "position"))
      change(
        {
          ...draft,
          layout: {
            ...draft.layout,
            nodes: Object.fromEntries(updated.map((n) => [n.id, n.position])),
          },
        },
        false,
      );
    if (changes.some((c) => c.type === "remove")) {
      const definition = removeSelection(
        draft.definition,
        changes.filter((c) => c.type === "remove").map((c) => c.id),
        [],
      );
      change({
        ...draft,
        definition,
        layout: pruneLayout(draft.layout, definition),
      });
    }
  };
  const onEdgesChange = (changeset: EdgeChangeset) => {
    const changes = changeset.toArray();
    const removed = changes.filter((c) => c.type === "remove").map((c) => c.id);
    if (removed.length)
      change({
        ...draft,
        definition: removeSelection(draft.definition, [], removed),
      });
  };
  const drop = (e: DragEvent) => {
    e.preventDefault();
    add(
      e.dataTransfer.getData("application/dataflow-node"),
      flow.screenToFlowPosition({ x: e.clientX, y: e.clientY }),
    );
  };
  return (
    <div
      ref={container}
      className={`pipeline-designer ${max ? "maximized" : ""}`}
    >
      <header className="pipeline-heading">
        <div>
          <label>
            <span className="pipeline-title-label">Название потока</span>
            <input
              disabled={busy}
              aria-label="Название потока"
              maxLength={200}
              value={draft.name}
              onChange={(e) => change({ ...draft, name: e.target.value })}
            />
          </label>
          <details>
            <summary>Сведения и описание</summary>
            <div className="pipeline-heading-details">
              <textarea
                disabled={busy}
                aria-label="Описание потока"
                value={draft.description}
                maxLength={4096}
                onChange={(e) =>
                  change({ ...draft, description: e.target.value })
                }
              />
              <small>
                Draft · ревизия {draft.revision} ·{" "}
                {validation?.state ?? "Проверка…"} · только проектирование
              </small>
            </div>
          </details>
        </div>
        <div className="actions">
          <button disabled={busy} onClick={() => void save()}>
            Сохранить
          </button>
          <button disabled={busy} onClick={() => void save(true)}>
            Сохранить версию
          </button>
          <button disabled={busy} onClick={() => setHistory(true)}>
            Версии / Plan / SQL
          </button>
        </div>
      </header>
      {Boolean(error) && (
        <div className="pipeline-error">
          <ErrorBox error={error} />
          <button
            onClick={() => {
              if (
                window.confirm(
                  "Загрузить сохранённый поток? Несохранённые изменения будут потеряны.",
                )
              ) {
                busyRef.current = true;
                setBusy(true);
                void q
                  .refetch()
                  .then((result) => {
                    if (!mounted.current) return;
                    if (result.error) {
                      setError(result.error);
                    } else if (result.isSuccess && result.data) {
                      accept(result.data);
                      undo.current = [];
                      redo.current = [];
                      setError(undefined);
                    }
                  })
                  .finally(() => {
                    busyRef.current = false;
                    if (mounted.current) setBusy(false);
                  });
              }
            }}
          >
            Перезагрузить сохранённый draft
          </button>
        </div>
      )}
      <div className="pipeline-toolbar" inert={busy}>
        <PrepareRun pipelineId={pipeId} />
        <button disabled={!undo.current.length} onClick={() => undoRedo()}>
          Undo
        </button>
        <button disabled={!redo.current.length} onClick={() => undoRedo(true)}>
          Redo
        </button>
        <button disabled={!selected.length} onClick={duplicate}>
          Дублировать
        </button>
        <button
          disabled={!selected.length && !selectedEdges.length}
          onClick={remove}
        >
          Удалить
        </button>
        <button
          onClick={() =>
            change({
              ...draft,
              layout: {
                ...draft.layout,
                nodes: autoLayout(
                  draft.definition,
                  draft.layout,
                  parseFloat(
                    getComputedStyle(document.documentElement).fontSize,
                  ) / 16,
                ).nodes,
              },
            })
          }
        >
          Расположить
        </button>
        <label>
          <input
            type="checkbox"
            checked={draft.layout.snap_to_grid}
            onChange={(e) =>
              change({
                ...draft,
                layout: { ...draft.layout, snap_to_grid: e.target.checked },
              })
            }
          />
          Привязка
        </label>
        <label>
          <input
            type="checkbox"
            checked={draft.layout.grid}
            onChange={(e) =>
              change({
                ...draft,
                layout: { ...draft.layout, grid: e.target.checked },
              })
            }
          />
          Сетка
        </label>
        <button onClick={() => setPalette(!palette)}>Компоненты</button>
        <button onClick={() => setInspector(!inspector)}>Inspector</button>
        <button onClick={() => setMax(!max)}>
          {max ? "Восстановить" : "Максимизировать canvas"}
        </button>
        <button
          onClick={() =>
            void downloadPipeline(pipeId, "svg")
              .then(() =>
                useSession
                  .getState()
                  .log("success", "Визуальная схема потока экспортирована"),
              )
              .catch(setError)
          }
        >
          SVG
        </button>
      </div>
      <div
        className="pipeline-body"
        inert={busy}
        style={
          {
            "--pipeline-inspector-width": `${width / 16}rem`,
          } as React.CSSProperties
        }
      >
        {palette && (
          <aside className="pipeline-palette" aria-label="Компоненты ETL">
            {registry.map((r) => (
              <button
                draggable
                key={r.type}
                onDragStart={(e) =>
                  e.dataTransfer.setData("application/dataflow-node", r.type)
                }
                onClick={() => add(r.type)}
              >
                {r.label}
                <small>{r.type}</small>
              </button>
            ))}
          </aside>
        )}
        <div
          className="pipeline-canvas"
          onDragOver={(e) => {
            e.preventDefault();
            e.dataTransfer.dropEffect = "move";
          }}
          onDrop={drop}
        >
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={canvasTypes}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={connect}
            isValidConnection={(c) =>
              canConnect(
                draft.definition,
                c.source ?? "",
                c.sourceHandle ?? "out",
                c.target ?? "",
                c.targetHandle ?? "in",
                registry,
              )
            }
            onSelectionChange={selectionChanged}
            onNodeDragStart={() => {
              if (current.current) {
                undo.current = [...undo.current, current.current].slice(-100);
                redo.current = [];
              }
            }}
            onNodeClick={(_, node) => {
              setSelected([node.id]);
              setInspector(true);
            }}
            onPaneClick={() => setContext(undefined)}
            onPaneContextMenu={(e) => {
              e.preventDefault();
              setContext({ x: e.clientX, y: e.clientY });
            }}
            onNodeContextMenu={(e, node) => {
              e.preventDefault();
              setSelected([node.id]);
              setContext({ x: e.clientX, y: e.clientY });
            }}
            onMoveEnd={(_, viewport) =>
              change(
                {
                  ...current.current!,
                  layout: { ...current.current!.layout, viewport },
                },
                false,
              )
            }
            defaultViewport={draft.layout.viewport}
            snapToGrid={draft.layout.snap_to_grid}
            snapGrid={[20, 20]}
            minZoom={0.2}
            maxZoom={2}
            deleteKeyCode={null}
            multiSelectionKeyCode={["Meta", "Control"]}
            selectionOnDrag
          >
            <Controls />
            <MiniMap pannable zoomable />
            {draft.layout.grid && <Background gap={20} />}
          </ReactFlow>
          {!draft.definition.nodes.length && (
            <div className="pipeline-canvas-empty">
              Добавьте компонент из палитры или перетащите его на canvas
            </div>
          )}
        </div>
        {inspector && (
          <>
            <div
              className="pipeline-inspector-resizer"
              role="separator"
              aria-label="Ширина Inspector"
              aria-orientation="vertical"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft") setWidth(Math.min(720, width + 20));
                if (e.key === "ArrowRight") setWidth(Math.max(260, width - 20));
              }}
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                const x = e.clientX,
                  start = width;
                const element = e.currentTarget;
                const move = (event: PointerEvent) =>
                  setWidth(
                    Math.max(260, Math.min(720, start + x - event.clientX)),
                  );
                const up = () => {
                  element.removeEventListener("pointermove", move);
                  element.removeEventListener("pointerup", up);
                };
                element.addEventListener("pointermove", move);
                element.addEventListener("pointerup", up);
              }}
            />
            <aside
              className="pipeline-inspector"
              style={{ width: `${width / 16}rem` }}
              aria-label="Inspector узла"
            >
              {active ? (
                <Inspector
                  key={active.id}
                  onClose={() => setInspector(false)}
                  node={active}
                  attributes={inputs}
                  output={validation?.schemas[active.id] ?? []}
                  onChange={(n) => {
                    const latest = current.current;
                    if (
                      !latest ||
                      !latest.definition.nodes.some((old) => old.id === n.id)
                    )
                      return;
                    change({
                      ...latest,
                      definition: {
                        ...latest.definition,
                        nodes: latest.definition.nodes.map((old) =>
                          old.id === n.id ? n : old,
                        ),
                      },
                    });
                  }}
                />
              ) : (
                <p>Выберите узел для настройки.</p>
              )}
            </aside>
          </>
        )}
      </div>
      <section
        className={`pipeline-validation ${showIssues ? "expanded" : "collapsed"}`}
      >
        <div className="actions">
          <strong>Валидация: {validation?.state ?? "выполняется"}</strong>
          <button
            onClick={async () => {
              try {
                const v = await pipelineApi.validate(pipeId, draft.definition);
                setValidation(v);
                useSession
                  .getState()
                  .log(
                    v.issues.some((i) => i.severity === "ERROR")
                      ? "error"
                      : "success",
                    `Валидация потока: ${v.state}; замечаний ${v.issues.length}.`,
                  );
              } catch (e) {
                setError(e);
              }
            }}
          >
            Проверить
          </button>
          <button
            aria-expanded={showIssues}
            aria-controls="pipeline-issues"
            onClick={() => setShowIssues(!showIssues)}
          >
            {showIssues ? "Скрыть замечания" : "Замечания"} (
            {validation?.issues.length ?? 0})
          </button>
        </div>
        {showIssues && (
          <div id="pipeline-issues" className="pipeline-issues">
            {validation?.issues.map((issue, i) => (
              <button
                className={`pipeline-issue ${issue.severity.toLowerCase()}`}
                key={i}
                onClick={() => {
                  if (issue.node_id) {
                    setSelected([issue.node_id]);
                    setInspector(true);
                    void flow.fitView({
                      nodes: [{ id: issue.node_id }],
                      duration: 200,
                      maxZoom: 1,
                    });
                  }
                }}
              >
                {issue.severity} · {issue.message}
              </button>
            ))}
          </div>
        )}
        <small>
          Структурная проверка не заменяет preflight и проверки данных. Загрузка
          требует отдельного подтверждения сохранённой версии.
        </small>
      </section>
      {context && (
        <div
          className="pipeline-context"
          style={{ left: context.x, top: context.y }}
          role="menu"
        >
          <button
            onClick={() => {
              duplicate();
              setContext(undefined);
            }}
          >
            Дублировать узлы
          </button>
          <button
            onClick={() => {
              copy.current = {
                definition: draft.definition,
                layout: draft.layout,
                selected,
              };
              setContext(undefined);
            }}
          >
            Копировать
          </button>
          <button
            onClick={() => {
              paste();
              setContext(undefined);
            }}
          >
            Вставить
          </button>
          <button
            onClick={() => {
              remove();
              setContext(undefined);
            }}
          >
            Удалить
          </button>
          <button onClick={() => setContext(undefined)}>Закрыть</button>
        </div>
      )}
      {history && (
        <Versions
          pipeline={saved}
          onClose={() => setHistory(false)}
          onRestore={(p) => {
            accept(p);
            undo.current = [];
            redo.current = [];
          }}
        />
      )}
    </div>
  );
}
