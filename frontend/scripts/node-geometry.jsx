import { createRoot } from "react-dom/client";
import { ReactFlow } from "@xyflow/react";
import { CanvasNode } from "../src/features/pipelines/Designer";
import { fallbackRegistry } from "../src/features/pipelines/types";
import "../src/styles/console.css";

const root = createRoot(document.getElementById("root"));
const nodeTypes = { pipeline: CanvasNode };
const registry = [
  ...fallbackRegistry,
  fallbackRegistry.find((r) => r.type === "Source"),
];
const edges = fallbackRegistry.flatMap((r) =>
  r.inputs.map((port) => ({
    id: r.type + "-" + port,
    source: port === "right" ? "Other" : "Source",
    target: r.type,
    sourceHandle: "out",
    targetHandle: port,
  })),
);
window.draw = ({ count, long, zoom, scale, theme }) => {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.setProperty("--ui-scale", scale);
  const nodes = registry.map((r, i) => {
    const id = i === 13 ? "Other" : r.type;
    const columns = Array.from({ length: count }, (_, j) => ({
      id: String(j),
      name:
        j === 0
          ? "left.id"
          : long && j === 1
            ? "long_attribute_".repeat(4)
            : "field" + j,
      data_type: "bigint",
    }));
    return {
      id,
      type: "pipeline",
      position: {
        x: scale * (i % 4) * 360,
        y: scale * Math.floor(i / 4) * 540,
      },
      data: {
        registry: r,
        node: {
          type: r.type,
          label: long ? r.type + " very_long_label".repeat(2) : r.type,
        },
        columns,
        errors: 0,
      },
    };
  });
  root.render(
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      viewport={{ x: 20, y: 20, zoom }}
    />,
  );
};
