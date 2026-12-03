import { create } from "zustand";
import type { Definition, Layout } from "./types";
export interface DraftBuffer {
  name: string;
  description: string;
  revision: number;
  definition: Definition;
  layout: Layout;
}
interface UI {
  tabs: { id: string; name: string }[];
  buffers: Record<string, DraftBuffer>;
  open: (id: string, name: string) => void;
  close: (id: string) => void;
  buffer: (id: string, value: DraftBuffer) => void;
  discard: (id: string) => void;
}
export const usePipelineUI = create<UI>((set) => ({
  tabs: [],
  buffers: {},
  open: (id, name) =>
    set((s) => ({
      tabs: s.tabs.some((t) => t.id === id)
        ? s.tabs.map((t) => (t.id === id ? { id, name } : t))
        : [...s.tabs, { id, name }],
    })),
  close: (id) =>
    set((s) => {
      const buffers = { ...s.buffers };
      delete buffers[id];
      return { tabs: s.tabs.filter((t) => t.id !== id), buffers };
    }),
  buffer: (id, value) =>
    set((s) => ({ buffers: { ...s.buffers, [id]: value } })),
  discard: (id) =>
    set((s) => {
      const buffers = { ...s.buffers };
      delete buffers[id];
      return { buffers };
    }),
}));
