"""Flows 3 and 11, exclusively on a new locally cached Oracle Free image."""
import asyncio
from decimal import Decimal
import json
from pathlib import Path
import sys
import traceback
from time import sleep
from uuid import uuid4

from live import HERE, Harness, Stand, simple, remote_info
from dataflow_manager.connectors.metadata import relational_object
from dataflow_manager.connectors.formats import write_batch

sys.path.append(str(HERE.parent / "v052"))
import oracle_stand as oracle

oracle.PRIVATE = HERE / ".private" / "oracle"
oracle.REFERENCE = HERE / "oracle-reference.json"
oracle.IMAGE = oracle.FULL_IMAGE
docker = oracle.docker


def isolated(*args, **kwargs):
    args = [v.replace("dfm_v052_oracle_", "dfm_v054_oracle_") for v in args]
    if args[0] == "create":
        args[1:1] = ["--pull", "never", "--log-driver", "none"]
    assert args[0] != "logs"
    out = docker(*args, **kwargs)
    if args[0] == "exec" and any("orapki" in v or "lsnrctl" in v for v in args):
        return "Command completed"
    return out


oracle.docker = isolated


def boot():
    image = docker("image", "inspect", "--format", "{{.Id}}", oracle.FULL_IMAGE).strip()
    assert image.startswith("sha256:")
    assert not docker("ps", "--filter", "name=dfm_v054_greenplum_", "-q").strip()
    if not oracle.REFERENCE.exists():
        oracle.create()
    state, registry = oracle.load()
    assert state["image"] == oracle.FULL_IMAGE
    assert docker("inspect", "--format", "{{.Image}}", state["container_id"]).strip() == image
    for _ in range(120):
        try:
            if "READ WRITE" in oracle.sql(state, "select open_mode from v$pdbs where name='FREEPDB1';"):
                break
        except RuntimeError:
            pass
        sleep(2)
    else:
        raise RuntimeError("ORACLE_NOT_READY")
    if not state.get("port"):
        oracle.tls()
    state, registry = oracle.load()
    state["purpose"] = "v054_oracle_isolated"
    # The v052 helper validates its own purpose; leave its private assertion intact.
    ref = json.loads(oracle.REFERENCE.read_text())
    ref["purpose"] = state["purpose"]
    oracle.REFERENCE.write_text(json.dumps(ref, indent=2)+"\n")
    print("Oracle ready", state["port"], flush=True)


def stop():
    state, _ = oracle.load()
    assert state["image"] == oracle.FULL_IMAGE
    cid = state["container_id"]
    assert docker("inspect","--format","{{.Name}}",cid).strip() == "/dfm_v054_oracle_"+state["run_id"]
    docker("stop", "--time", "60", cid, timeout=90)
    assert docker("inspect", "--format", "{{.State.Status}}", cid).strip()=="exited"
    ref = json.loads(oracle.REFERENCE.read_text())
    ref["stopped"] = True
    oracle.REFERENCE.write_text(json.dumps(ref,indent=2)+"\n")
    print("Oracle stopped")


async def main(uid):
    import fastavro
    import pyarrow as pa
    from uuid import UUID
    h = Harness(Stand(uid))
    state, _ = oracle.load()
    assert state["image"] == oracle.FULL_IMAGE and state["port"] != 5432
    remote = remote_info(json.loads((HERE / "remote-hdfs.json").read_text())["id"])
    h.report.update(hdfs=remote["id"], oracle=state["run_id"], image=state["image"])
    user = "DFM54_" + h.uid.upper()
    password = "A" + uuid4().hex + "b7"
    expected = [(Decimal(1), "alpha"), (Decimal(2), "002"), (Decimal(3), None)]
    columns = [dict(name="id",data_type="numeric(18,0)",nullable=False),
               dict(name="name",data_type="text",nullable=True)]
    try:
        oracle.sql(state,f"""alter session set container=FREEPDB1;
create user "{user}" identified by "{password}";
grant create session to "{user}";
alter user "{user}" quota 10M on users;
create table "{user}"."People" ("id" NUMBER(18,0) NOT NULL PRIMARY KEY,"name" VARCHAR2(64 CHAR));
""")
        h.ca.write_bytes(h.ca.read_bytes() + Path(state["ca_file"]).read_bytes() + Path(remote["ca_file"]).read_bytes())
        h.migrate()
        h.register("local_fs",dict(root="demo"),{},"none")
        h.register("hdfs",remote["config"],remote["auth"],"password")
        sid = h.register("oracle",dict(host="127.0.0.1",port=state["port"],service_name="FREEPDB1"),
                         dict(username=user,password=password),"password")
        await h.start()
        batch = pa.RecordBatch.from_pylist([dict(id=i,name=n) for i,n in expected],
            schema=pa.schema([pa.field("id",pa.decimal128(18,0),False),pa.field("name",pa.string())]))
        write_batch(h.root/"input.xlsx",batch,"xlsx")
        with h.client("oracle") as client:
            client.check()
            h.report["server_version"] = client.server_version
            meta = client.metadata(dict(name="People"))
        obj = relational_object(str(sid),meta)
        snap = h.connections.worker_snapshot(sid)
        saved = h.connections.publish_metadata(sid,snap["revision"],dict(format_version=2,connector_id="oracle",
            server_version=meta["server_version"],scope=[user],completeness="visible_only",objects=[obj]))
        table = h.pipelines.run("binding",sid,UUID(saved["id"]),0)
        await h.flow(3,simple(h.file("local_fs","input.xlsx","xlsx",columns=columns),table))
        with h.client("oracle") as client:
            with client.connection.cursor() as cursor:
                cursor.execute('SELECT "id","name" FROM "People" ORDER BY "id"',fetch_decimals=True)
                assert cursor.fetchall() == expected
        h.passed("3",destination="Oracle TCPS, direct ordered SELECT",rows=len(expected),exact=True)
        await h.flow(11,simple(table,h.file("hdfs",h.uid+"/export/","avro",columns=columns)))
        with h.client("hdfs") as storage:
            key=h.uid+"/export/"+str(h.run_ids[-1])+"/target/part-00000.avro"
            path=h.dir/"oracle-validation.avro"
            storage.download(key,path,max_bytes=65536,expected=storage.stat(key),cancel=lambda:None)
            with path.open("rb") as stream:
                assert sorted((r["id"],r["name"]) for r in fastavro.reader(stream)) == expected
        h.passed("11",destination="HDFS, direct fastavro OCF reader",rows=len(expected),exact=True)
    finally:
        if h.controller:
            await h.controller.shutdown()
        h.engine.dispose()
        h.report["execution_ids"]=[str(v) for v in h.run_ids]
        (HERE/"oracle-storage-results.json").write_text(json.dumps(h.report,indent=2)+"\n")


if __name__ == "__main__":
    try:
        if sys.argv[1] == "boot":
            boot()
        elif sys.argv[1] == "stop":
            stop()
        else:
            asyncio.run(main(sys.argv[1]))
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,"code",""),[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
