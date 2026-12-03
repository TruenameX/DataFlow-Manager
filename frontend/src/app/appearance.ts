import { useEffect, useRef, useState } from "react";
import { usePreferences, type Preferences } from "../stores/workspace";

// Preferences store panel sizes in logical pixels at the 16px base, never physical device pixels.
export function remFactor(scale: number) {
  const computed = Number.parseFloat(
    getComputedStyle(document.documentElement).fontSize,
  );
  return Number.isFinite(computed) && computed > 0
    ? computed / 16
    : scale / 100;
}
export function useAppearance(p: Preferences) {
  const [narrow, setNarrow] = useState(
    window.innerWidth / (p.scale / 100) <= 1050,
  );
  const previousNarrow = useRef<boolean | undefined>(undefined);
  useEffect(() => {
    const root = document.documentElement;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    root.style.setProperty("--ui-scale", String(p.scale / 100));
    root.dataset.density = p.density;
    const applyTheme = () => {
      root.dataset.theme =
        p.theme === "system" ? (media.matches ? "dark" : "light") : p.theme;
    };
    const layout = () => {
      const width = window.innerWidth / remFactor(p.scale);
      const small = width <= 1050;
      root.dataset.layout =
        width <= 760
          ? "small"
          : small
            ? "narrow"
            : width <= 1200
              ? "medium"
              : width >= 1700
                ? "wide"
                : "desktop";
      setNarrow(small);
      if (small && previousNarrow.current !== true)
        usePreferences.getState().set({ explorer: false, output: false });
      previousNarrow.current = small;
    };
    applyTheme();
    layout();
    media.addEventListener("change", applyTheme);
    window.addEventListener("resize", layout);
    return () => {
      media.removeEventListener("change", applyTheme);
      window.removeEventListener("resize", layout);
    };
  }, [p.scale, p.theme, p.density]);
  return narrow;
}
