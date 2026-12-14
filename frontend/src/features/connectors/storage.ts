export function isStorage(id?: string) {
  return ["s3", "local_fs", "sftp", "hdfs"].includes(id ?? "");
}

export type Profile = {
  connector_id: string;
  status: string;
  driver_available: boolean;
  available_formats?: string[];
};

// Imported bindings must also pass the current catalog check before a live action.
export function storageReady(id: string, profiles?: Profile[]) {
  return (
    profiles?.some(
      (p) =>
        p.connector_id === id && p.status === "available" && p.driver_available,
    ) ?? false
  );
}
