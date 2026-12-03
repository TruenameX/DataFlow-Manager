import { create } from "zustand";
export interface MetadataTab {
  key: string;
  snapshot: string;
  index: number;
  name: string;
  source: string;
}
interface State {
  handled: Record<string, boolean>;
  handleJob: (id: string) => void;
  jobs: Record<string, string>;
  setJob: (source: string, id: string) => void;
  source: string;
  snapshot: string;
  active: string;
  tabs: MetadataTab[];
  selectSource: (source: string) => void;
  selectSnapshot: (snapshot: string) => void;
  open: (tab: Omit<MetadataTab, "key">) => void;
  close: (key: string) => void;
}
export const useMetadata = create<State>((set) => ({
  source: "",
  snapshot: "",
  active: "",
  tabs: [],
  jobs: {},
  handled: {},
  handleJob: (id) => set((s) => ({ handled: { ...s.handled, [id]: true } })),
  setJob: (source, id) => set((s) => ({ jobs: { ...s.jobs, [source]: id } })),
  selectSource: (source) => set({ source, snapshot: "", active: "" }),
  selectSnapshot: (snapshot) => set({ snapshot, active: "" }),
  open: (tab) =>
    set((s) => {
      const key = tab.snapshot + ":" + tab.index;
      return {
        source: tab.source,
        snapshot: tab.snapshot,
        active: key,
        tabs: s.tabs.some((t) => t.key === key)
          ? s.tabs
          : [...s.tabs, { ...tab, key }],
      };
    }),
  close: (key) =>
    set((s) => ({
      tabs: s.tabs.filter((t) => t.key !== key),
      active: s.active === key ? "" : s.active,
    })),
}));
