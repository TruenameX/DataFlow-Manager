import { useLayoutEffect, useRef, useState } from "react";
import type { Attribute, Expr } from "./types";
export function MappingVisual({
  attributes,
  targets,
  fields,
  selected,
  onSelect,
  onMap,
}: {
  attributes: Attribute[];
  targets: Attribute[];
  fields: { target?: unknown; expression?: unknown }[];
  selected?: string;
  onSelect: (id: string) => void;
  onMap: (target: string, input: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [paths, setPaths] = useState<string[]>([]);
  useLayoutEffect(() => {
    const root = ref.current;
    if (!root) return;
    const measure = () => {
      const box = root.getBoundingClientRect();
      const input = Array.from(
        root.querySelectorAll<HTMLElement>("[data-input-id]"),
      ).find((e) => e.dataset.inputId === selected);
      if (!input) {
        setPaths([]);
        return;
      }
      const start = input.getBoundingClientRect();
      const matches = fields
        .filter(
          (f) =>
            (f.expression as Expr)?.kind === "attribute" &&
            (f.expression as { id: string }).id === selected,
        )
        .slice(0, 30);
      setPaths(
        matches.flatMap((f) => {
          const target = Array.from(
            root.querySelectorAll<HTMLElement>("[data-target-id]"),
          ).find((e) => e.dataset.targetId === f.target);
          if (!target) return [];
          const end = target.getBoundingClientRect();
          const x = start.right - box.left,
            y = start.top + start.height / 2 - box.top,
            tx = end.left - box.left,
            ty = end.top + end.height / 2 - box.top;
          return [
            `M ${x} ${y} C ${(x + tx) / 2} ${y}, ${(x + tx) / 2} ${ty}, ${tx} ${ty}`,
          ];
        }),
      );
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(root);
    return () => observer.disconnect();
  }, [selected, fields, attributes, targets]);
  return (
    <div ref={ref} className="mapping-visual">
      <svg
        aria-label="Связи выбранного атрибута"
        className="mapping-connectors"
      >
        {paths.map((d, i) => (
          <path
            key={i}
            d={d}
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
          />
        ))}
      </svg>
      <div>
        <strong>Вход</strong>
        {attributes.slice(0, 30).map((a) => (
          <button
            key={a.id}
            data-input-id={a.id}
            aria-pressed={selected === a.id}
            onClick={() => onSelect(a.id)}
          >
            {a.name}
            <small>{a.data_type}</small>
          </button>
        ))}
      </div>
      <span aria-hidden="true">→</span>
      <div>
        <strong>Цель</strong>
        {targets.map((t) => (
          <button
            key={t.id}
            data-target-id={t.id}
            disabled={!selected}
            onClick={() => selected && onMap(t.id, selected)}
          >
            {t.name}
            <small>
              {t.data_type}
              {!t.nullable ? " · обязательно" : ""}
            </small>
          </button>
        ))}
      </div>
    </div>
  );
}
