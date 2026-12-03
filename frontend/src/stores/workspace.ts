import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { CheckCode } from "../api/client";
export const scales = [90, 100, 110, 125, 150] as const;
export type InterfaceScale = (typeof scales)[number];
export interface Preferences {
  scale: InterfaceScale;
  theme: "light" | "dark" | "system";
  density: "standard" | "compact" | "comfortable";
  explorerWidth: number;
  outputHeight: number;
  explorer: boolean;
  output: boolean;
  expandedNav: boolean;
}
export const defaults: Preferences = {
  scale: 100,
  theme: "system",
  density: "standard",
  explorerWidth: 280,
  outputHeight: 200,
  explorer: true,
  output: false,
  expandedNav: false,
};
export const usePreferences = create<
  Preferences & {
    set: (value: Partial<Preferences>) => void;
    reset: () => void;
  }
>()(
  persist((set) => ({ ...defaults, set, reset: () => set(defaults) }), {
    name: "dfm-ui-v2",
    partialize: ({
      theme,
      scale,
      density,
      explorerWidth,
      outputHeight,
      explorer,
      output,
      expandedNav,
    }) => ({
      theme,
      scale,
      density,
      explorerWidth,
      outputHeight,
      explorer,
      output,
      expandedNav,
    }),
    merge: (stored, current) => {
      const s = (stored ?? {}) as Partial<Preferences>;
      return {
        ...current,
        theme: ["light", "dark", "system"].includes(s.theme ?? "")
          ? s.theme
          : defaults.theme,
        scale: scales.includes(s.scale as InterfaceScale)
          ? s.scale
          : defaults.scale,
        density: ["compact", "standard", "comfortable"].includes(
          s.density ?? "",
        )
          ? s.density
          : defaults.density,
        explorerWidth:
          typeof s.explorerWidth === "number" &&
          Number.isFinite(s.explorerWidth)
            ? Math.max(220, Math.min(420, s.explorerWidth))
            : 280,
        outputHeight:
          typeof s.outputHeight === "number" && Number.isFinite(s.outputHeight)
            ? Math.max(120, Math.min(600, s.outputHeight))
            : 200,
        ...Object.fromEntries(
          ["explorer", "output", "expandedNav"]
            .filter((k) => typeof s[k as keyof Preferences] === "boolean")
            .map((k) => [k, s[k as keyof Preferences]]),
        ),
      } as typeof current;
    },
  }),
);
export interface Check {
  code: CheckCode;
  version: string;
  at: number;
  duration?: number;
}
export interface Operation {
  id: number;
  at: number;
  kind: "info" | "success" | "error";
  text: string;
}
interface Session {
  tabs: string[];
  dirty: Record<string, boolean>;
  checks: Record<string, Check>;
  operations: Operation[];
  open: (id: string) => void;
  close: (id: string) => void;
  mark: (id: string, dirty: boolean) => void;
  check: (id: string, value: Check) => void;
  forget: (id: string) => void;
  log: (kind: Operation["kind"], text: string) => void;
  clear: () => void;
}
let sequence = 0;
export const useSession = create<Session>((set) => ({
  tabs: [],
  dirty: {},
  checks: {},
  operations: [],
  open: (id) =>
    set((s) => ({ tabs: s.tabs.includes(id) ? s.tabs : [...s.tabs, id] })),
  close: (id) =>
    set((s) => ({
      tabs: s.tabs.filter((t) => t !== id),
      dirty: { ...s.dirty, [id]: false },
    })),
  mark: (id, dirty) => set((s) => ({ dirty: { ...s.dirty, [id]: dirty } })),
  check: (id, value) => set((s) => ({ checks: { ...s.checks, [id]: value } })),
  forget: (id) =>
    set((s) => {
      const checks = { ...s.checks };
      delete checks[id];
      return { checks };
    }),
  log: (kind, text) => {
    set((s) => ({
      operations: [
        { id: ++sequence, at: Date.now(), kind, text },
        ...s.operations,
      ].slice(0, 200),
    }));
    if (kind === "error") usePreferences.getState().set({ output: true });
  },
  clear: () => set({ operations: [] }),
}));
