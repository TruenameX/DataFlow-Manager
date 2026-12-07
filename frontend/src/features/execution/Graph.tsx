import { useMemo } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { usePreferences } from "../../stores/workspace";
import { remFactor } from "../../app/appearance";
import { states, type Plan, type NodeExecution, type Outcome } from "./api";

interface StageData extends Record<string, unknown> {
  name: string;
  state: string;
  detail: string;
}
function StageNode({ data }: NodeProps<Node<StageData>>) {
  return (
    <div className={"execution-stage state-" + data.state.toLowerCase()}>
      <Handle type="target" position={Position.Left} />
      <strong>{data.name}</strong>
      <span>{states[data.state] ?? data.state}</span>
      <small>{data.detail}</small>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { stage: StageNode };
export default function ExecutionGraph({
  plan,
  nodes,
  outcomes,
  select,
}: {
  plan: Plan;
  nodes: NodeExecution[];
  outcomes: Outcome[];
  select: (id: string) => void;
}) {
  const scale = usePreferences((s) => s.scale);
  const graph = useMemo(() => {
    const depth = new Map<string, number>();
    const rows = new Map<number, number>();
    const factor = remFactor(scale);
    const visual: Node<StageData>[] = [];
    const edges: { id: string; source: string; target: string }[] = [];
    for (const stage of plan.stages) {
      const d = Math.max(
        0,
        ...stage.dependencies.map((p) => (depth.get(p) ?? 0) + 1),
      );
      depth.set(stage.id, d);
      const row = rows.get(d) ?? 0;
      rows.set(d, row + 1);
      const result = nodes.find((n) => n.stage_id === stage.id);
      visual.push({
        id: stage.id,
        type: "stage",
        position: { x: d * 330 * factor, y: row * 190 * factor },
        data: {
          name: stage.id,
          state: result?.state ?? "PENDING",
          detail:
            stage.nodes.length > 1
              ? `Общая стадия · ${stage.nodes.length} узлов`
              : `${stage.kind} · ${stage.output_schema.length} атрибутов`,
        },
      });
      stage.dependencies.forEach((p) =>
        edges.push({ id: p + "_" + stage.id, source: p, target: stage.id }),
      );
    }
    for (const target of plan.targets) {
      const d = (depth.get(target.mapping_node) ?? 0) + 1;
      const row = rows.get(d) ?? 0;
      rows.set(d, row + 1);
      visual.push({
        id: target.node_id,
        type: "stage",
        position: { x: d * 330 * factor, y: row * 190 * factor },
        data: {
          name: target.binding.schema + "." + target.binding.name,
          state:
            outcomes.find((t) => t.node_id === target.node_id)?.state ??
            "NOT_STARTED",
          detail: target.mode.toUpperCase() + " · отдельная транзакция",
        },
      });
      edges.push({
        id: target.node_id + "_load",
        source: target.mapping_node,
        target: target.node_id,
      });
    }
    return { nodes: visual, edges };
  }, [plan, nodes, outcomes, scale]);
  return (
    <div className="execution-graph" aria-label="Граф физических стадий">
      <ReactFlow
        key={scale}
        nodes={graph.nodes}
        edges={graph.edges}
        nodeTypes={nodeTypes}
        nodesDraggable={false}
        nodesConnectable={false}
        fitView
        fitViewOptions={{
          nodes: graph.nodes.slice(0, 3).map((n) => ({ id: n.id })),
          minZoom: 1,
          maxZoom: 1,
          padding: 0.15,
        }}
        minZoom={0.15}
        maxZoom={2}
        onNodeClick={(_, n) => select(n.id)}
        onNodeDoubleClick={(_, n) => select(n.id)}
      >
        <Background />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable />
      </ReactFlow>
    </div>
  );
}
