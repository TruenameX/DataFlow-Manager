import {
  id,
  type Definition,
  type GraphEdge,
  type GraphNode,
  type Layout,
  type RegistryNode,
} from "./types";
export function canConnect(
  definition: Definition,
  source: string,
  source_port: string,
  target: string,
  target_port: string,
  registry: RegistryNode[],
) {
  if (source === target) return false;
  const a = definition.nodes.find((n) => n.id === source),
    b = definition.nodes.find((n) => n.id === target);
  if (!a || !b) return false;
  if (
    !registry.find((r) => r.type === a.type)?.outputs.includes(source_port) ||
    !registry.find((r) => r.type === b.type)?.inputs.includes(target_port)
  )
    return false;
  if (
    definition.edges.some(
      (e) => e.target === target && e.target_port === target_port,
    )
  )
    return false;
  const seen = new Set<string>();
  const visit = (n: string): boolean => {
    if (n === source) return true;
    if (seen.has(n)) return false;
    seen.add(n);
    return definition.edges
      .filter((e) => e.source === n)
      .some((e) => visit(e.target));
  };
  return !visit(target);
}
export function autoLayout(
  definition: Definition,
  layout: Layout,
  scale = 1,
): Layout {
  const ranks = new Map<string, number>();
  const remaining = new Set(definition.nodes.map((n) => n.id));
  for (let pass = 0; pass < definition.nodes.length; pass++)
    for (const n of [...remaining]) {
      const parents = definition.edges
        .filter((e) => e.target === n)
        .map((e) => e.source);
      if (parents.every((p) => ranks.has(p))) {
        ranks.set(
          n,
          parents.length
            ? Math.max(...parents.map((p) => ranks.get(p)!)) + 1
            : 0,
        );
        remaining.delete(n);
      }
    }
  let fallback = 0;
  for (const n of remaining) ranks.set(n, fallback++);
  const rows = new Map<number, number>();
  return {
    ...layout,
    nodes: Object.fromEntries(
      definition.nodes.map((n) => {
        const rank = ranks.get(n.id) ?? 0;
        const row = rows.get(rank) ?? 0;
        rows.set(rank, row + 1);
        return [n.id, { x: rank * 360 * scale, y: row * 260 * scale }];
      }),
    ),
  };
}
export function duplicateSelection(
  definition: Definition,
  layout: Layout,
  selected: string[],
) {
  const chosen = definition.nodes.filter((n) => selected.includes(n.id));
  const ids = new Map<string, string>(chosen.map((n) => [n.id, id()]));
  const remap = (v: unknown): unknown => {
    if (typeof v === "string") {
      for (const [old, next] of ids)
        if (v === old || v.startsWith(old + ":"))
          return next + v.slice(old.length);
      return v;
    }
    if (Array.isArray(v)) return v.map(remap);
    if (v && typeof v === "object")
      return Object.fromEntries(
        Object.entries(v).map(([k, value]) => [k, remap(value)]),
      );
    return v;
  };
  const nodes = chosen.map((n) => ({
    ...n,
    id: ids.get(n.id)!,
    label: n.label + " copy",
    config: remap(n.config) as GraphNode["config"],
  }));
  const edges = definition.edges
    .filter((e) => ids.has(e.source) && ids.has(e.target))
    .map((e) => ({
      ...e,
      id: id(),
      source: ids.get(e.source)!,
      target: ids.get(e.target)!,
    }));
  const positions = { ...layout.nodes };
  for (const n of chosen) {
    const p = layout.nodes[n.id] ?? { x: 0, y: 0 };
    positions[ids.get(n.id)!] = { x: p.x + 48, y: p.y + 48 };
  }
  return {
    definition: {
      ...definition,
      nodes: [...definition.nodes, ...nodes],
      edges: [...definition.edges, ...edges],
    },
    layout: { ...layout, nodes: positions },
    selected: nodes.map((n) => n.id),
  };
}
export function removeSelection(
  definition: Definition,
  selected: string[],
  edges: string[] = [],
): Definition {
  return {
    ...definition,
    nodes: definition.nodes.filter((n) => !selected.includes(n.id)),
    edges: definition.edges.filter(
      (e) =>
        !selected.includes(e.source) &&
        !selected.includes(e.target) &&
        !edges.includes(e.id),
    ),
  };
}
export function edge(
  source: string,
  target: string,
  source_port = "out",
  target_port = "in",
): GraphEdge {
  return { id: id(), source, target, source_port, target_port };
}

/** Join identities are taken from the server's new derived schemas, never inferred types. */
export function reconcileClonedAttributes(
  definition: Definition,
  original: import("./types").Validation,
  derived: import("./types").Validation,
  ids: Map<string, string>,
): Definition {
  const corrections = new Map<string, string>();
  const renamed = (value: string) => {
    if (corrections.has(value)) return corrections.get(value)!;
    for (const [old, next] of ids)
      if (value === old || value.startsWith(old + ":"))
        return next + value.slice(old.length);
    return value;
  };
  for (const oldId of original.order) {
    const nextId = ids.get(oldId);
    if (!nextId) continue;
    for (const attribute of original.schemas[oldId] ?? []) {
      if (!attribute.input_id || !attribute.input_port) continue;
      const match = (derived.schemas[nextId] ?? []).find(
        (a) =>
          a.input_id === renamed(attribute.input_id!) &&
          a.input_port === attribute.input_port,
      );
      if (match) {
        corrections.set(attribute.id, match.id);
        corrections.set(nextId + attribute.id.slice(oldId.length), match.id);
      }
    }
  }
  const walk = (value: unknown): unknown =>
    typeof value === "string"
      ? (corrections.get(value) ?? value)
      : Array.isArray(value)
        ? value.map(walk)
        : value && typeof value === "object"
          ? Object.fromEntries(
              Object.entries(value).map(([k, v]) => [k, walk(v)]),
            )
          : value;
  return {
    ...definition,
    nodes: definition.nodes.map((n) =>
      idsHas(n.id)
        ? { ...n, config: walk(n.config) as GraphNode["config"] }
        : n,
    ),
  };
  function idsHas(next: string) {
    return [...ids.values()].includes(next);
  }
}

export function pruneLayout(layout: Layout, definition: Definition): Layout {
  const present = new Set(definition.nodes.map((n) => n.id));
  return {
    ...layout,
    nodes: Object.fromEntries(
      Object.entries(layout.nodes).filter(([id]) => present.has(id)),
    ),
  };
}
