"""Synthetic local CSV publication, independent CSV verification and manifest replay."""
from contextlib import closing
import csv
import json
import os
from pathlib import Path
import platform
import resource
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from dataflow_manager.connectors.configuration import LocalConfig
from dataflow_manager.connectors.file_dataset import batches, file_object
from dataflow_manager.connectors.local_fs import LocalStorage
from dataflow_manager.connectors.publication import publish
from dataflow_manager.execution.control import Control
from dataflow_manager.execution.domain import Limits
from dataflow_manager.execution.runtime import connection_store

HERE = Path(__file__).resolve().parent
N = 100005
PREFIX = "measure/"
FIELDS = ("id", "quarter", "payload")
LIMITS = Limits.parse({"batch_rows": 2000, "memory_mb": 32, "rss_mb": 256,
                       "disk_mb": 128, "threads": 1, "deadline_seconds": 180})


def peak():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def verify(row, seen, expected_quarter=None):
    i, quarter, payload = row
    assert 0 <= i < N and not seen[i]
    assert quarter == i % 4 and (expected_quarter is None or quarter == expected_quarter)
    assert payload == "xy" * 1536 + f"-{i:08d}"
    seen[i] = 1


def run(root, control, storage):
    import duckdb
    import pyarrow
    result = {"platform": platform.system() + " " + platform.machine(), "pyarrow": pyarrow.__version__,
              "duckdb": duckdb.__version__, "limits": LIMITS.json(), "write_batches": 0, "read_batches": 0}
    source = {"connector_id": "local_fs", "id": str(uuid4())}
    cols = [{"name": name, "data_type": dtype, "nullable": False}
            for name, dtype in zip(FIELDS, ("bigint", "integer", "text"))]
    params = {"name": PREFIX, "format": "csv", "columns": cols, "partition_columns": ["quarter"]}
    target = file_object(source, storage, params, "metadata")
    start = perf_counter()
    db = control.duck = connection_store(control.directory, LIMITS)
    result["duckdb_effective_limit"] = db.execute("SELECT current_setting('memory_limit')").fetchone()[0]
    cursor = db.execute("""SELECT i, (i%4)::integer, repeat('xy',1536)||'-'||lpad(i::varchar,8,'0')
                           FROM range(?) AS t(i)""", [N])

    def stream():
        while rows := cursor.fetchmany(LIMITS.batch_rows):
            control.check()
            result["write_batches"] += 1
            yield rows

    effect = {"created_objects": [], "acknowledged_rows": 0, "file_metrics": {}}
    outcome = {"rows_transferred": 0}
    publish(storage, target, PREFIX, stream(), cols, control, effect, outcome, lambda _: None)
    assert outcome["state"] == "PUBLISHED" and outcome["rows_transferred"] == N
    assert effect["acknowledged_rows"] == N and effect["cleanup_confirmed"]
    result["write_seconds"] = round(perf_counter() - start, 3)
    # Independent oracle: filesystem traversal, stdlib csv, no SDK reader/schema/manifest.
    begin = perf_counter()
    seen = bytearray(N)
    paths = sorted((root / PREFIX).glob("quarter=*/*.csv"))
    partitions = set()
    for path in paths:
        q = int(path.parent.name.split("=")[1])
        partitions.add(q)
        with path.open(encoding="utf8", newline="") as stream_in:
            rows = csv.reader(stream_in, strict=True)
            assert tuple(next(rows)) == FIELDS
            for i, quarter, text in rows:
                verify((int(i), int(quarter), text), seen, q)
    assert all(seen) and partitions == set(range(4))
    size = sum(p.stat().st_size for p in paths)
    assert size == effect["file_metrics"]["bytes_written"] and len(paths) == effect["file_metrics"]["files"]
    result.update(files=len(paths), bytes=size, partitions=len(partitions), stdlib_csv_exact_rows=sum(seen),
                  independent_seconds=round(perf_counter() - begin, 3))
    begin = perf_counter()
    seen = bytearray(N)
    params["manifest_key"] = PREFIX + "_manifest.json"
    binding = file_object(source, storage, params, "metadata")
    for rows in batches(storage, binding, control, LIMITS, FIELDS):
        assert len(rows) <= LIMITS.batch_rows
        result["read_batches"] += 1
        for row in rows:
            verify(tuple(row[name] for name in FIELDS), seen)
    assert all(seen)
    result.update(read_seconds=round(perf_counter() - begin, 3), sdk_exact_rows=sum(seen))
    params["partition_filters"] = {"quarter": "2"}
    binding = file_object(source, storage, params, "metadata")
    seen = bytearray(N)
    for rows in batches(storage, binding, control, LIMITS, FIELDS):
        for row in rows:
            verify(tuple(row[name] for name in FIELDS), seen, 2)
    assert sum(seen) == len(range(2, N, 4))
    result.update(filtered_exact_rows=sum(seen), peak_rss_bytes=peak(), total_seconds=round(perf_counter() - start, 3))
    assert size > LIMITS.memory_mb * 1024 ** 2
    result["scope"] = "LocalStorage + publish + file_dataset.batches, standalone process. DuckDB memory limit applies to generator only. Peak RSS measured, no OS memory cap."
    return result


def main():
    if not __debug__:
        raise SystemExit("ASSERTIONS_REQUIRED")
    private = HERE / ".private"
    private.mkdir(mode=0o700, exist_ok=True)
    if private.is_symlink() or private.stat().st_mode & 0o077:
        raise RuntimeError("INSECURE_TEST_ROOT")
    with TemporaryDirectory(dir=private, prefix="perf-") as temp:
        root = Path(temp) / "root"
        work = Path(temp) / "scratch"
        root.mkdir(mode=0o700)
        work.mkdir(mode=0o700)
        info = root.stat()
        config = {"profile": {"path": str(root), "identity": [info.st_dev, info.st_ino]}}
        with patch.dict(os.environ, DATAFLOW_FILE_ROOTS=json.dumps(config)), \
                LocalStorage(LocalConfig(root="profile")) as storage, \
                closing(Control(LIMITS, work, lambda _: None)) as control:
            result = run(root, control, storage)
    assert not Path(temp).exists()
    result["cleanup"] = "verified removal of isolated root and staging directory"
    (HERE / "performance-results.json").write_text(json.dumps(result, indent=2) + "\n")
    print("PASS exact rows, manifest replay and partition filter")


if __name__ == "__main__":
    main()
