"""v054-only Vertica CE bootstrap, HDFS/ORC → Vertica → MinIO/Avro acceptance."""
import asyncio
import json
import os
from pathlib import Path
import sys
import traceback
from time import sleep
from uuid import UUID

import fastavro
from live import Harness, Stand, remote_info, HERE, EXPECTED, simple
from minio_live import minio
from dataflow_manager.connectors.metadata import relational_object

sys.path.append(str(HERE.parent/"v053"))
import vertica_stand as vt

vt.PRIVATE = HERE/".private"/"vertica"
vt.REFERENCE = HERE/"vertica-reference.json"
_orig = vt.docker


def isolated(*args,**kwargs):
    # The v053 wrapper already suppresses stderr/stdout on failure and
    # refuses to return a private-key marker even for successful commands.
    args=[arg.replace("dfm_v053_vertica_", "dfm_v054_vertica_") for arg in args]
    if isinstance(kwargs.get("input"),bytes):
        kwargs["input"]=kwargs["input"].replace(b"/opt/vertica/log/dfm_cert_setup.log",b"/dev/null")
    if "create_db" in args:
        sleep(4)
    return _orig(*args,**kwargs)


vt.docker=isolated


def create():
    import vertica_bootstrap
    import vertica_setup
    os.umask(0o077)
    if vt.REFERENCE.exists():
        raise RuntimeError("ALREADY_REGISTERED")
    state,path=vt.create()
    state["database"]="dfm_v054"
    state["volume"]=state["network"]=state["network"].replace("dfm_v053_", "dfm_v054_")
    vt.save(state,path)
    vt.attest(state)
    vertica_bootstrap.main()
    vertica_setup.main()


def resume():
    import vertica_bootstrap
    import vertica_setup
    os.umask(0o077)
    state,_=vt.load()
    vt.attest(state)
    assert not state.get("server_version") and state["database"]=="dfm_v054"
    probe=vt.docker("exec",state["container_id"],"bash","-c",
        "if pgrep -f '^/opt/vertica/bin/node_management_agent' >/dev/null;then echo NMA; fi; "
        "if test -d /data/dfm_v054;then echo CATALOG; fi")
    if probe!="NMA":
        print("NMA running", "NMA" in probe, "Catalog present", "CATALOG" in probe)
        raise RuntimeError("REVIEW_BEFORE_RETRY")
    def preserve_keys(*args,**kwargs):
        if args[:3]==("exec","-i","--user") and args[3]=="0":
            return
        return isolated(*args,**kwargs)
    vertica_bootstrap.docker=preserve_keys
    vertica_bootstrap.main()
    vertica_setup.main()


async def run(h,store,state):
    remote=remote_info(json.loads((HERE/"remote-hdfs.json").read_text())["id"])
    h.report.update(hdfs=remote["id"],vertica=state["run_id"],server=state["server_version"],
                    minio=store.version)
    h.seed()
    for ca in (state["ca_file"],remote["ca_file"],store.ca_file):
        h.ca.write_bytes(h.ca.read_bytes()+Path(ca).read_bytes())
    await h.start()
    h.register("hdfs",remote["config"],remote["auth"],"password")
    h.register("s3",store.config.model_dump(mode="json"),
               {k:v.get_secret_value() for k,v in store.auth if v},"session_token")
    with h.client("hdfs") as storage:
        storage.mkdir(h.uid)
        storage.put(h.uid+"/input.orc",h.root/"people.orc",cancel=lambda:None)
    sid=h.register("vertica",dict(host="127.0.0.1",port=state["port"],database=state["database"],schema_name="etl"),
                   json.loads(Path(state["auth_file"]).read_text()),"password")
    name="flow_"+h.uid
    vt.sql(state,"CREATE TABLE etl."+name+" (id INT NOT NULL PRIMARY KEY ENABLED,name VARCHAR(128)) ORDER BY id UNSEGMENTED ALL NODES;"
                 "GRANT SELECT,INSERT,UPDATE ON etl."+name+" TO synthetic;"
                 "GRANT SELECT ON etl."+name+" TO readonly;")
    with h.client("vertica") as native:
        meta=native.metadata({"name":name})
    obj=relational_object(str(sid),meta)
    snap=h.connections.worker_snapshot(sid)
    saved=h.connections.publish_metadata(sid,snap["revision"],dict(format_version=2,connector_id="vertica",
        server_version=meta["server_version"],scope=["synthetic"],completeness="visible_only",objects=[obj]))
    table=h.pipelines.run("binding",sid,UUID(saved["id"]),0)
    await h.flow(12,simple(h.file("hdfs",h.uid+"/input.orc","orc"),table))
    with h.client("vertica") as native:
        cursor=native.connection.cursor("list")
        cursor.execute("SELECT id,name FROM etl."+name+" ORDER BY id",use_prepared_statements=False)
        assert [tuple(row) for row in cursor.fetchall()]==EXPECTED
    h.passed("12",destination="Vertica native SELECT ORDER BY id",rows=len(EXPECTED),exact=True)
    await h.flow(13,simple(table,h.file("s3","runs/output/","avro")))
    key="runs/output/"+str(h.run_ids[-1])+"/target/part-00000.avro"
    path=h.dir/"check.avro"
    store.connector.download(key,path,max_bytes=65536)
    with path.open("rb") as f:
        assert sorted((row["id"],row["name"]) for row in fastavro.reader(f))==EXPECTED
    h.passed("13",destination="MinIO fastavro.reader direct",rows=len(EXPECTED),exact=True)


async def main(uid):
    h=Harness(Stand(uid))
    state,_=vt.load()
    vt.attest(state)
    assert state["server_version"]=="25.4.0-0"
    try:
        with minio() as store:
            await run(h,store,state)
    finally:
        if h.controller:await h.controller.shutdown()
        h.engine.dispose()
        h.report["execution_ids"]=[str(v) for v in h.run_ids]
        (HERE/"vertica-storage-results.json").write_text(json.dumps(h.report,indent=2)+"\n")


def stop():
    evidence=json.loads((HERE/"vertica-storage-results.json").read_text())
    state,_=vt.load()
    vt.attest(state)
    assert evidence["vertica"]==state["run_id"]
    pg=Stand(evidence["stand"])
    vt.docker("stop",state["container_id"])
    vt.docker("stop",pg.state["container"])
    print("Stopped only labelled v054 Vertica and PG")


if __name__=="__main__":
    try:
        if sys.argv[1]=="create": create()
        elif sys.argv[1]=="stop": stop()
        elif sys.argv[1]=="resume": resume()
        else: asyncio.run(main(sys.argv[1]))
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,"code",""),[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
