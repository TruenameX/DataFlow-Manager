import { QueryClient, useQuery } from "@tanstack/react-query";
import { api } from "./client";
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false },
    mutations: { retry: false, gcTime: 0 },
  },
});
export const useSources = () =>
  useQuery({
    queryKey: ["sources"],
    queryFn: ({ signal }) => api.list(signal),
  });
export const useSource = (id: string) =>
  useQuery({
    queryKey: ["source", id],
    queryFn: ({ signal }) => api.get(id, signal),
    enabled: !!id,
  });
export async function refreshSources() {
  await queryClient.invalidateQueries({ queryKey: ["sources"] });
  await queryClient.invalidateQueries({ queryKey: ["metadata"] });
}
