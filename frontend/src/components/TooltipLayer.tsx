import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

// A single portal avoids clipping tooltips inside scrolling Explorer/table/tab panels.
export function TooltipLayer() {
  const [target, setTarget] = useState<HTMLElement>();
  const ref = useRef<HTMLDivElement>(null);
  const [point, setPoint] = useState({ left: 0, top: 0 });
  useEffect(() => {
    const show = (event: Event) => {
      const node =
        event.target instanceof Element
          ? event.target.closest<HTMLElement>("[data-tooltip]")
          : null;
      setTarget(node ?? undefined);
    };
    const hide = () => setTarget(undefined);
    document.addEventListener("pointerover", show);
    document.addEventListener("focusin", show);
    document.addEventListener("pointerout", hide);
    document.addEventListener("focusout", hide);
    window.addEventListener("resize", hide);
    document.addEventListener("scroll", hide, true);
    document.addEventListener("keydown", hide);
    return () => {
      document.removeEventListener("pointerover", show);
      document.removeEventListener("focusin", show);
      document.removeEventListener("pointerout", hide);
      document.removeEventListener("focusout", hide);
      window.removeEventListener("resize", hide);
      document.removeEventListener("scroll", hide, true);
      document.removeEventListener("keydown", hide);
    };
  }, []);
  useLayoutEffect(() => {
    if (!target || !ref.current) return;
    const box = target.getBoundingClientRect();
    const tip = ref.current.getBoundingClientRect();
    setPoint({
      left: Math.max(8, Math.min(box.left, window.innerWidth - tip.width - 8)),
      top: Math.max(
        8,
        Math.min(box.bottom + 8, window.innerHeight - tip.height - 8),
      ),
    });
  }, [target]);
  return target?.isConnected
    ? createPortal(
        <div ref={ref} className="tooltip" role="tooltip" style={point}>
          {target.dataset.tooltip}
        </div>,
        document.body,
      )
    : null;
}
