"""Verify 0009 -> 0010 on a new v054 PostgreSQL stand with a legacy S3 snapshot."""
import asyncio
import json
import os
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import traceback
from uuid import UUID

from live import COLUMNS, EXPECTED, HERE, Harness, Stand, simple
from minio_live import minio
from dataflow_manager.security.crypto import CryptoService

BASELINE = "0009_analytical_connectors"
TARGET = "0010_storage"
TABLES = (
    "data_sources", "metadata_snapshots", "pipelines", "pipeline_versions",
    "execution_target_grants", "execution_runs", "execution_nodes",
    "execution_target_outcomes", "execution_events",
)


def legacy_dataset(sid, config):
    # Only a v053 descriptor for a new prefix is required. This path never reads object data.
    registry = json.loads((HERE.parent / "v053/release-integrity.json").read_text())
    ref, = [a for a in registry["archives"] if a["path"].endswith(".whl")]
    wheel = HERE.parents[1] / ref["path"]
    assert sha256(wheel.read_bytes()).hexdigest() == ref["sha256"]
    code = """
from types import SimpleNamespace
import json,sys
sys.path.insert(0,sys.argv[1])
from dataflow_manager.connectors import metadata
from dataflow_manager.connectors.configuration import S3Config
assert metadata.__file__.startswith(sys.argv[1])
value=json.load(sys.stdin)
obj=metadata.s3_object(value['sid'],SimpleNamespace(config=S3Config.model_validate_json(json.dumps(value['config']))),
    dict(name='runs/legacy/',format='parquet',columns=value['columns']))
print(json.dumps(obj))
"""
    result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(wheel)],
                            input=json.dumps(dict(sid=str(sid), config=config, columns=COLUMNS)),
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError("LEGACY_DESCRIPTOR_FAILED")
    return json.loads(result.stdout)


def capture(h):
    counts, digests = {}, {}
    with h.pg18.connect(h.pg18.database) as conn:
        conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for table in TABLES:
            rows = conn.execute(f"SELECT to_jsonb(t)::text FROM public.{table} t ORDER BY 1").fetchall()
            assert rows
            counts[table] = len(rows)
            digests[table] = sha256(repr(rows).encode()).digest()
        conn.execute("ROLLBACK")
    return counts, digests


async def verify(h, s3):
    assert h.revision() == BASELINE
    assert h.pg18.port != 5432
    h.ca.write_bytes(h.ca.read_bytes() + Path(s3.ca_file).read_bytes())
    config = s3.config.model_dump(mode="json")
    credentials = {k: v.get_secret_value() for k, v in s3.auth if v}
    sid = h.register("s3", config, credentials, "session_token")
    obj = legacy_dataset(sid, config)
    target = h.bind("s3", obj)
    assert target["kind"] == "files" and "file_spec" not in target

    fixture = h.fixture(h.pg18, [
        "CREATE TABLE etl.people(id bigint NOT NULL,name text)",
        "INSERT INTO etl.people VALUES (1,'alpha'),(2,'002'),(3,NULL)",
        "CREATE TABLE etl.dest(id bigint NOT NULL,name text)",
    ], write=True)
    bindings = fixture["bindings"]
    await h.start(migrate=False)
    await h.flow("legacy_pg", simple(bindings["people"], bindings["dest"]))
    await h.flow("legacy_minio", simple(bindings["people"], target))
    await h.controller.shutdown()
    h.controller = None
    assert h.revision() == BASELINE
    before = capture(h)
    h.migrate(TARGET)
    assert h.revision() == TARGET
    assert capture(h) == before
    crypto = CryptoService(h.key)
    assert json.loads(crypto.decrypt(h.connections.worker_snapshot(sid)["token"])) == credentials
    assert crypto.decrypt(h.connections.worker_snapshot(fixture["source_id"])["token"]) == fixture["password"]
    assert h.pipelines.run("binding", sid, UUID(target["snapshot_id"]), 0) == target
    assert h.rows(fixture, "SELECT * FROM etl.dest ORDER BY id") == EXPECTED
    import duckdb
    prefix = f"runs/legacy/{h.run_ids[-1]}/target/"
    with h.client("s3") as storage:
        items, _ = storage.manifest(prefix + "_manifest.json", prefix)
        assert len(items) == 1
        path = h.dir / "validation.parquet"
        try:
            storage.download(items[0]["key"], path, max_bytes=65536, expected=items[0])
            with duckdb.connect() as db:
                assert db.execute("SELECT * FROM read_parquet(?) ORDER BY id", [str(path)]).fetchall() == EXPECTED
        finally:
            path.unlink(missing_ok=True)
    with h.pg18.connect(h.pg18.database) as conn:
        profile = conn.execute("SHOW server_version").fetchone()[0]
    return dict(status="PASS", baseline=BASELINE, revision=TARGET, server_version=profile,
                stand=h.pg18.state["run_id"], port=h.pg18.port, run=h.uid,
                runtime="v054 harness, synthetic PG and MinIO ETL on schema 0009",
                legacy_s3_dataset="v0.5.3 release wheel, SHA-256 verified",
                unchanged_tables=before[0], credentials_decrypted_and_compared=True,
                post_migration_exact_pg_rows=True, post_migration_exact_minio_parquet_rows=True,
                legacy_binding_unchanged=True, minio=s3.version, protected_resources_touched=False)


async def main(uid):
    h = Harness(Stand(uid))
    try:
        with minio() as s3:
            result = await verify(h, s3)
        result["disposable_minio_closed"] = True
        (HERE / "migration-results.json").write_text(json.dumps(result, indent=2) + "\n")
        print("PASS schema 0009 -> 0010, exact PostgreSQL and MinIO, unchanged grants and histories")
    finally:
        if h.controller:
            await h.controller.shutdown()
        h.engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main(sys.argv[1]))
    except Exception as error:
        print(type(error).__name__, [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(error.__traceback__)])
        sys.exit(1)
