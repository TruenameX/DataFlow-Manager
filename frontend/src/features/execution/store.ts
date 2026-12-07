import { create } from "zustand";
interface UI {
  tabs: { id: string; name: string }[];
  open: (id: string, name: string) => void;
  close: (id: string) => void;
}
// Only ephemeral safe identifiers/names. Server run state stays in Query.
export const useExecutionUI = create<UI>((set) => ({
  tabs: [],
  open: (id, name) =>
    set((s) => ({
      tabs: s.tabs.some((t) => t.id === id)
        ? s.tabs.map((t) => (t.id === id ? { id, name } : t))
        : [...s.tabs, { id, name }],
    })),
  close: (id) => set((s) => ({ tabs: s.tabs.filter((t) => t.id !== id) })),
}));
