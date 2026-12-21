"""TA04. Adapter-level round trips, only on the registered disposable ST05 session."""
if not __debug__:
    raise RuntimeError('Assertions required for ST05')
import csv
import json
import os
import platform
import re
import sys
import tempfile
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
from ipaddress import ip_network
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
MANIFEST = json.loads((HERE / "CANDIDATE_MANIFEST.json").read_text())
SESSION = MANIFEST["candidate"][:12]
WORK = Path("/private/tmp") / ("dfm-st05-" + SESSION)
HARNESS = WORK / "tests/v054"
assert __debug__ and sys.flags.isolated and SESSION == "fa11ceb01bc8"
assert WORK.resolve() == WORK and WORK.stat().st_uid == os.geteuid()
assert not WORK.stat().st_mode & 0o077 and HARNESS.resolve() == HARNESS
assert json.loads((WORK / ".owner").read_text()) == [
    os.getuid(), WORK.stat().st_dev, WORK.stat().st_ino, SESSION]
assert sha256((HARNESS / "minio_live.py").read_bytes()).hexdigest() == MANIFEST["sha256"]["tests/v054/minio_live.py"]
sys.path[:0] = [str(REPO / "src"), str(HARNESS)]

import minio_live
from remote_stand import BASE, IMAGES, SIDE, docker
from dataflow_manager.connectors.configuration import LocalConfig
from dataflow_manager.connectors.file_dataset import batches, file_object, listing, verify
from dataflow_manager.connectors.formats import REGISTRY
from dataflow_manager.connectors.hdfs import HDFSStorage
from dataflow_manager.connectors.local_fs import LocalStorage
from dataflow_manager.connectors.publication import publish
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.connectors.sftp import SFTPStorage
from dataflow_manager.execution.domain import Limits
from dataflow_manager.security.network_policy import NetworkPolicy, NetworkTarget

COLS = [dict(name="id", data_type="bigint", nullable=False),
        dict(name="name", data_type="text", nullable=True)]
ROWS = [(1, "Москва"), (2, "002"), (3, None)]
EXPECTED = [dict(id=i, name=n) for i, n in ROWS]
FORMATS = ("csv", "jsonl", "json", "parquet", "orc", "avro", "xlsx")
assert set(FORMATS) == set(REGISTRY)


def remote(backend, uid):
    assert re.fullmatch("[0-9a-f]{12}", uid)
    registry = BASE / (uid + ".json")
    assert registry.resolve() == registry and BASE.is_relative_to(WORK)
    assert registry.is_file() and not registry.stat().st_mode & 0o077
    assert registry.stat().st_uid == os.geteuid()
    info = json.loads(registry.read_text())
    assert info["id"] == uid and info["storage"] == backend
    units = [(info["container"], IMAGES[backend])]
    if backend == "hdfs":
        units.append((info["gateway"], SIDE))
        assert Path(info["ca_file"]).resolve().is_relative_to(BASE / uid)
    records = json.loads((WORK / "registry.json").read_text())["items"]
    for cid, image in units:
        assert re.fullmatch("[0-9a-f]{64}", cid)
        assert records[cid]["uid"] == uid and not records[cid]["removed"]
        assert docker("inspect", "--format", "{{.Image}}", cid) == records[cid]["image"]
        check = '{{.Id}} {{index .Config.Labels "dfm.v054"}} {{index .Config.Labels "dfm.st05"}} {{.Config.Image}} {{.State.Running}}'
        assert docker("inspect", "--format", check, cid).split() == [cid, uid, SESSION, image, "true"]
    cfg = info["config"]
    port = cfg["port"]
    assert cfg["host"] == "127.0.0.1" and 1024 < port < 65536 and port != 5432
    ports = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Ports}}", info["container"]))
    assert ports["9843/tcp" if backend == "hdfs" else "22/tcp"] == [
        dict(HostIp="127.0.0.1", HostPort=str(port))]
    os.environ["DATAFLOW_REMOTE_PROFILES"] = json.dumps([dict(backend=backend, username="files", **cfg)])
    policy = NetworkPolicy((NetworkTarget(cfg["host"], frozenset([port]), (ip_network("127.0.0.1/32"),)),))
    adapter = HDFSStorage if backend == "hdfs" else SFTPStorage
    return adapter(cfg, info["auth"], ca_file=info.get("ca_file"), policy=policy)


@contextmanager
def connect(backend, ref, tmp, result):
    if backend == "local_fs":
        root = tmp / "root"
        root.mkdir(mode=0o700)
        st = root.stat()
        os.environ["DATAFLOW_FILE_ROOTS"] = json.dumps(
            {"demo": dict(path=str(root), identity=[st.st_dev, st.st_ino])})
        with LocalStorage(LocalConfig(root="demo")) as client:
            yield client
    elif backend == "s3":
        with minio_live.minio() as stand:
            assert stand.config.port != 5432 and stand.config.host == "127.0.0.1"
            assert stand.connector.versioning() == "Enabled"
            result.update(id=stand.work.name, versioning="Enabled", sha256=minio_live.DIGEST,
                          port=stand.config.port)
            yield stand.connector
        assert not stand.work.exists()
        result["removed"] = True
    else:
        result["id"] = ref
        with remote(backend, ref) as client:
            yield client


def direct(path, fmt):
    """Read outside DFM; ORC/Avro/XLSX share codec libraries with production."""
    if fmt == "csv":
        with path.open(encoding="utf8", newline="") as src:
            assert list(csv.reader(src)) == [["id", "name"]] + [
                [str(i), n if n is not None else r"\N"] for i, n in ROWS]
        return "csv"
    if fmt == "jsonl":
        actual = [json.loads(line) for line in path.read_bytes().splitlines()]
    elif fmt == "json":
        actual = json.loads(path.read_bytes())
    elif fmt == "parquet":
        import duckdb
        with duckdb.connect(":memory:", config={"threads": 1, "autoinstall_known_extensions": False}) as db:
            assert db.read_parquet(str(path)).fetchall() == ROWS
        return "duckdb"
    elif fmt == "orc":
        import pyarrow.orc
        actual = pyarrow.orc.read_table(path).to_pylist()
    elif fmt == "avro":
        import fastavro
        with path.open("rb") as src:
            actual = list(fastavro.reader(src))
    else:
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True)
        try:
            assert list(book["Data"].values) == [("id", "name"), *ROWS]
        finally:
            book.close()
        return "openpyxl"
    assert actual == EXPECTED
    return {"avro": "fastavro", "orc": "pyarrow.orc"}.get(fmt, "json")


def test_pair(client, backend, fmt, prefix, tmp, result):
    src = dict(id=str(uuid4()), connector_id=backend)
    control = SimpleNamespace(directory=tmp, check=lambda: None)
    target = file_object(src, client, dict(name=prefix, format=fmt, columns=COLS), "metadata")
    part = prefix + "part-00000." + fmt
    manifest = prefix + "_manifest.json"
    effect = dict(created_objects=[], acknowledged_rows=0)
    outcome = dict(rows_transferred=0)
    publish(client, target, prefix, [ROWS], COLS, control, effect, outcome, lambda _: None,
            operation=minio_live.operation(fmt) if backend == "s3" else None)
    assert outcome == dict(state="PUBLISHED", rows_transferred=len(ROWS))
    assert effect["published_objects"] == [part] and effect["created_objects"] == [part, manifest]
    assert effect["acknowledged_rows"] == len(ROWS) and not effect["partial"] and effect["cleanup_confirmed"]
    result.update(publication=outcome["state"], acknowledged_rows=effect["acknowledged_rows"])
    field = "key" if backend == "s3" else "path"
    stat = client.metadata if backend == "s3" else client.stat
    head = stat(part)
    size = head["size"]
    assert 4 < size < 65536
    page = listing(client, backend, prefix)
    assert not page.get("cursor")
    assert {item[field]: item["size"] for item in page["items"]} == {part: size, manifest: stat(manifest)["size"]}
    result.update(listing=True, size=size)
    download = tmp / ("read." + fmt)
    client.download(part, download, max_bytes=size, expected=head, cancel=control.check)
    data = download.read_bytes()
    assert len(data) == size and client.read_range(part, 1, 3, expected=head) == data[1:4]
    result.update(range_read=True, sha256=sha256(data).hexdigest(), direct_reader=direct(download, fmt))
    bad = tmp / "rejected"
    for expected, limit, code in [(dict(head, size=size+1), size+1, "schema_drift"),
                                  (head, size-1, "resource_limit")]:
        try:
            client.download(part, bad, max_bytes=limit, expected=expected, cancel=control.check)
        except ConnectorError as exc:
            assert exc.code == code and not bad.exists()
        else:
            raise AssertionError
        result[code + "_rejected"] = True
    doc = tmp / "manifest"
    client.download(manifest, doc, expected=stat(manifest), max_bytes=262144, cancel=control.check)
    value = json.loads(doc.read_bytes())
    assert value["state"] == "published" and value["format_version"] == 1
    obj, = value["objects"]
    assert obj[field] == part and obj["size"] == size and all(head[k] == v for k, v in obj.items())
    if backend == "s3":
        assert obj["version_id"] and obj["version_id"] != "null"
        if fmt == "parquet":
            schema, info = client.parquet_schema(part)
            assert schema.names == ["id", "name"] and info == head
            result["legacy_footer"] = True
    result.update(manifest_verified=True)
    params = dict(name=part, format=fmt)
    if fmt == "xlsx":
        assert file_object(src, client, params, "sheets")["sheets"] == ["Data"]
        result["sheets"] = True
    meta = file_object(src, client, dict(params, sample_data_read=True), "metadata")
    assert meta["native_metadata"]["objects"] == [head]
    assert [c["name"] for c in meta["columns"]] == ["id", "name"]
    types = [c["data_type"] for c in meta["columns"]]
    assert types == ["text" if fmt == "csv" else "bigint", "text"]
    assert meta["native_metadata"]["schema_origin"] == ("embedded" if REGISTRY[fmt].embedded else "sample")
    result.update(schema_origin=meta["native_metadata"]["schema_origin"], types=types)
    preview = file_object(src, client, dict(params, columns=COLS), "preview")
    assert preview["rows"] == [dict(id=str(i), name=n) for i, n in ROWS]
    result.update(preview_exact=True)
    binding = file_object(src, client, dict(name=prefix, format=fmt, manifest_key=manifest, columns=COLS), "metadata")
    assert verify(client, binding) == [head]
    groups = list(batches(client, binding, control, Limits(batch_rows=2), ["id", "name"]))
    result["batch_sizes"] = list(map(len, groups))
    assert max(map(len, groups)) <= 2
    actual = [r for batch in groups for r in batch]
    assert actual == EXPECTED and stat(part) == head
    assert sorted(tmp.iterdir()) == sorted((download, doc))
    result.update(identity_preserved=True, exact_values=True, status="PASS")


def diagnostic(exc):
    return dict(status="FAIL", error=type(exc).__name__,
                frames=[f"{Path(item.filename).name}:{item.lineno}" for item in traceback.extract_tb(exc.__traceback__)[-5:]])


def main(sftp, hdfs):
    os.umask(0o077)
    for name in list(os.environ):
        if name.startswith(("AWS_", "DATAFLOW_", "BOTO_")):
            del os.environ[name]
    os.environ.update(AWS_CONFIG_FILE=os.devnull, AWS_SHARED_CREDENTIALS_FILE=os.devnull,
                      AWS_EC2_METADATA_DISABLED="true", BOTO_CONFIG=os.devnull)
    output = HERE / "STORAGE_RESULTS.json"
    assert not output.exists()
    report = dict(candidate=MANIFEST["candidate"], started=datetime.now(timezone.utc).isoformat(),
                  command=f".venv/bin/python -IB tests/v054/st05/storage.py {sftp} {hdfs}",
                  system=platform.platform(), python=platform.python_version(), rows=ROWS, batch_rows=2,
                  versions={k: version(k) for k in ("pyarrow", "duckdb", "fastavro", "openpyxl", "paramiko", "boto3")},
                  scope="Real adapter and file_dataset calls, synthetic grants. No service API, supervisor or DB.",
                  script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(), storage={})
    with tempfile.TemporaryDirectory(dir=WORK, prefix="ta04-") as work:
        tempfile.tempdir = work
        for backend, ref in [("local_fs", None), ("s3", None), ("sftp", sftp), ("hdfs", hdfs)]:
            prefix = ("runs/" if backend == "s3" else "") + "ta04-" + uuid4().hex + "/"
            result = report["storage"][backend] = dict(prefix=prefix, formats={})
            try:
                with connect(backend, ref, Path(work), result) as client:
                    client.check()
                    result["check"] = "PASS"
                    for fmt in FORMATS:
                        row = result["formats"][fmt] = {}
                        try:
                            with tempfile.TemporaryDirectory(dir=work) as tmp:
                                test_pair(client, backend, fmt, prefix+fmt+"/", Path(tmp), row)
                        except Exception as exc:
                            row.update(diagnostic(exc))
                        print(backend, fmt, row["status"], row.get("frames", []), flush=True)
                result["status"] = "PASS" if all(x["status"] == "PASS" for x in result["formats"].values()) else "FAIL"
            except Exception as exc:
                result.update(diagnostic(exc))
                print(backend, result["error"], result["frames"], flush=True)
    assert not Path(work).exists()
    report["finished"] = datetime.now(timezone.utc).isoformat()
    report["passed"] = sum(x["status"] == "PASS" for v in report["storage"].values() for x in v["formats"].values())
    report["failed"] = sum(x["status"] == "FAIL" for v in report["storage"].values() for x in v["formats"].values())
    report["not_run"] = 28 - report["failed"] - report["passed"]
    failed = report["passed"] != 28 or any(v["status"] != "PASS" for v in report["storage"].values())
    if failed:
        output = HERE / f"STORAGE_ATTEMPT_{uuid4().hex[:12]}.json"
        print(output.name, flush=True)
    with output.open("x") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    return int(failed)


if __name__ == "__main__":
    assert len(sys.argv) == 3 and all(re.fullmatch("[0-9a-f]{12}", item) for item in sys.argv[1:])
    sys.exit(main(*sys.argv[1:]))
