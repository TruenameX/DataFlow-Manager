"""Flows 9 and 10 with fresh isolated synthetic HDFS and Greenplum objects."""
import asyncio
import json
import sys
from pathlib import Path
import traceback
from uuid import UUID
import pyarrow.orc
from live import Harness, Stand, remote_info, HERE, EXPECTED, simple
from gp_stand import gp
from greenplum_live import client, execute
from dataflow_manager.connectors.metadata import relational_object


async def main(uid):
    h=Harness(Stand(uid))
    state,_=gp.load()
    assert state["server_version"]=="7.1.0" and state["port"]!=5432
    remote=remote_info(json.loads((HERE/"remote-hdfs.json").read_text())["id"])
    h.report.update(hdfs=remote["id"],greenplum=state["run_id"],server=state["server_version"])
    try:
        h.seed()
        h.ca.write_bytes(h.ca.read_bytes()+Path(state["ca_file"]).read_bytes()+Path(remote["ca_file"]).read_bytes())
        await h.start()
        h.register("hdfs",remote["config"],remote["auth"],"password")
        with h.client("hdfs") as storage:
            storage.mkdir(h.uid)
            storage.put(h.uid+"/input.parquet",h.root/"people.parquet",cancel=lambda:None)
        sid=h.register("greenplum",dict(host="127.0.0.1",port=state["port"],database="synthetic",schema_name="etl"),
            json.loads((Path(state["private_dir"])/"auth.json").read_text()),"password")
        name="flow_"+h.uid
        with client("admin") as admin:
            execute(admin,"CREATE TABLE etl."+name+" (id bigint NOT NULL PRIMARY KEY,name text) DISTRIBUTED BY(id)")
            admin.connection.commit()
        with client() as native:
            meta=native.metadata({"name":name})
        obj=relational_object(str(sid),meta)
        snap=h.connections.worker_snapshot(sid)
        saved=h.connections.publish_metadata(sid,snap["revision"],dict(format_version=2,connector_id="greenplum",
            server_version=meta["server_version"],scope=["synthetic"],completeness="visible_only",objects=[obj]))
        table=h.pipelines.run("binding",sid,UUID(saved["id"]),0)
        await h.flow(9,simple(h.file("hdfs",h.uid+"/input.parquet","parquet"),table))
        with client("admin") as admin:
            assert execute(admin,"SELECT id,name FROM etl."+name+" ORDER BY id")==EXPECTED
        h.passed("9",destination="Greenplum admin SELECT ORDER BY id",rows=len(EXPECTED),exact=True)
        await h.flow(10,simple(table,h.file("hdfs",h.uid+"/out/","orc")))
        with h.client("hdfs") as storage:
            key=h.uid+"/out/"+str(h.run_ids[-1])+"/target/part-00000.orc"
            path=h.dir/"check.orc"
            storage.download(key,path,max_bytes=65536,expected=storage.stat(key),cancel=lambda:None)
            rows=pyarrow.orc.ORCFile(path).read().to_pylist()
            assert sorted((row["id"],row["name"]) for row in rows)==EXPECTED
        h.passed("10",destination="HDFS PyArrow ORCFile.read direct",rows=len(EXPECTED),exact=True)
    finally:
        if h.controller:await h.controller.shutdown()
        h.engine.dispose()
        h.report["execution_ids"]=[str(v) for v in h.run_ids]
        (HERE/"gp-storage-results.json").write_text(json.dumps(h.report,indent=2)+"\n")


if __name__=="__main__":
    try: asyncio.run(main(sys.argv[1]))
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,"code",""),[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
        sys.exit(1)
