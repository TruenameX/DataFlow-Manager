"""Real WebHDFS + SFTP probes. Do not print driver exceptions or data."""
from concurrent.futures import ThreadPoolExecutor
from ipaddress import ip_network
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import pyarrow as pa
from dataflow_manager.connectors import formats
from dataflow_manager.connectors.hdfs import HDFSStorage
from dataflow_manager.connectors.sftp import SFTPStorage
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.security.network_policy import NetworkPolicy, NetworkTarget
from remote_stand import HERE, BASE, IMAGES, docker


def verify(ref):
    assert len(ref) == 12 and ref.isalnum()
    info = json.loads((BASE/(ref+".json")).read_text())
    assert docker("inspect","--format",'{{index .Config.Labels "dfm.v054"}}',info["container"]) == ref
    return info


def main(uid):
    info = verify(uid)
    backend = info["storage"]
    storage = HDFSStorage if backend=="hdfs" else SFTPStorage
    config = info["config"]
    port = config["port"]
    policy = NetworkPolicy((NetworkTarget("127.0.0.1",frozenset([port]),(ip_network("127.0.0.1/32"),)),))
    result = dict(id=uid,backend=backend,image=IMAGES[backend],port=port,formats={})

    def connect(cfg=config, auth=info["auth"]):
        os.environ["DATAFLOW_REMOTE_PROFILES"] = json.dumps([dict(backend=backend,username="files",**cfg)])
        return storage(cfg,auth,ca_file=info.get("ca_file"),policy=policy)

    if backend=="sftp":
        try:
            connect(dict(config,host_key="SHA256:" + "A"*43))
            raise AssertionError("host key")
        except ConnectorError as error:
            if error.code!="authentication_error": raise
            result["host_key_mismatch"]="rejected"
        with connect(auth=info["key_auth"]) as remote:
            remote.check()
            result["ed25519_encrypted"]="ok"
    try:
        connect(auth={"username":"files","password":uuid4().hex})
        raise AssertionError("password")
    except ConnectorError as error:
        if error.code!="authentication_error": raise
        result["bad_password"]="rejected"
    with connect() as remote, TemporaryDirectory(dir=BASE) as work:
        folder = "trial-"+uuid4().hex[:12]
        result["folder"] = folder
        remote.mkdir(folder)
        values = [{"id": "00001","name":"Москва"}, {"id":"08","name":"Paris"}]
        batch = pa.RecordBatch.from_pylist(values)
        print("check & mkdir ok",flush=True)
        for fmt in ("csv","jsonl","json","parquet","orc","avro","xlsx"):
            key = folder + "/data." + fmt
            local, download = Path(work)/fmt, Path(work)/("read."+fmt)
            formats.write_batch(local,batch,fmt)
            key_info = remote.put(key,local,cancel=lambda:None)
            data = local.read_bytes()
            assert remote.read_range(key,1,4,expected=key_info)==data[1:5]
            remote.download(key,download,expected=key_info,max_bytes=len(data),cancel=lambda:None)
            assert download.read_bytes()==data
            output = [row for b in formats.read_batches(download,fmt,batch.schema,batch_rows=1) for row in b.to_pylist()]
            assert output==values
            result["formats"][fmt]=dict(bytes=len(data),write=True,read=True,range=True)
            print(fmt,"ok",flush=True)
        assert len(remote.list(folder))==7
        result["listing"]="ok"

        def compete(n):
            p = Path(work)/str(n)
            p.write_bytes(bytes([n])*1024)
            with connect() as client:
                try:
                    client.put(folder+"/single",p,cancel=lambda:None)
                except ConnectorError as error:
                    assert error.code=="object_exists"
                    assert client.cleanup_status=="confirmed"
                    return 0
                return n

        with ThreadPoolExecutor(2) as pool:
            wins = list(pool.map(compete,[1,2]))
        assert wins.count(0)==1
        name = folder+"/single"
        assert remote.read_range(name,0,1024,expected=remote.stat(name))==bytes([max(wins)])*1024
        result["concurrent_creation"]="one winner"
        def cancel():
            if remote.cleanup_status=="pending":
                raise ConnectorError("cancelled")
        try:
            remote.put(folder+"/cancel",local,cancel=cancel)
            raise AssertionError("cancellation")
        except ConnectorError as error:
            assert error.code=="cancelled"
            assert remote.cleanup_status=="confirmed"
            result["cancel_before_publish"]="confirmed cleanup"
        assert len(remote.list(folder))==8
        wrong=dict(key_info,size=key_info["size"]+1)
        for expected,limit,code in ((wrong,len(data),"schema_drift"), (key_info,1,"resource_limit")):
            try:
                remote.download(key,Path(work)/"forbidden",expected=expected,max_bytes=limit,cancel=lambda:None)
                raise AssertionError("limit or version mismatch")
            except ConnectorError as error:
                assert error.code==code
                assert not (Path(work)/"forbidden").exists()
        result["stale_version_and_size_limit"]="rejected"
        with connect() as faulty:
            rename = faulty._rename
            def lose_ack(temp,target):
                rename(temp,target)
                raise ConnectionResetError()
            faulty._rename=lose_ack
            uncertain=folder+"/uncertain.xlsx"
            try:
                faulty.put(uncertain,local,cancel=lambda:None)
                raise AssertionError("lost acknowledgement")
            except ConnectorError as error:
                assert error.code=="unknown_write_result" and faulty.cleanup_status=="unknown"
        assert remote.read_range(uncertain,0,len(data),expected=remote.stat(uncertain))==data
        result["lost_ack_injected_after_real_rename"]="unknown_write_result, verified bytes, no retry"
        if backend=="hdfs":
            part=folder+"/year=2026"
            remote.mkdir(part)
            key=part+"/data.parquet"
            local=Path(work)/"parquet"
            item=remote.put(key,local,cancel=lambda:None)
            assert remote.list(part)==[item]
            check=Path(work)/"partition-read"
            remote.download(key,check,max_bytes=65536,expected=item,cancel=lambda:None)
            assert check.read_bytes()==local.read_bytes()
            result["hive_path"]="mkdir, publish, list, download"
        if backend=="sftp":
            # Only inject a symlink into a unique owned fixture, outside SSH.
            docker("exec",info["container"],"ln","-s","/etc/passwd","/home/files/data/"+folder+"/testlink")
            try:
                remote.stat(folder+"/testlink")
                raise AssertionError("symlink")
            except ConnectorError as error:
                assert error.code=="network_policy_denied"
                result["symlink"]="rejected"
            finally:
                docker("exec",info["container"],"unlink","/home/files/data/"+folder+"/testlink")
            try:
                remote.client.stat("/etc/passwd")
                raise AssertionError("jail")
            except FileNotFoundError:
                result["chroot"]="verified"
    (HERE/("remote-"+backend+".json")).write_text(json.dumps(result,indent=2)+"\n")
    print("PASS",backend,flush=True)


if __name__=="__main__":
    failed=False
    for uid in sys.argv[1:]:
        try:
            main(uid)
        except Exception as exc:
            failed=True
            import traceback
            print(type(exc).__name__,getattr(exc,"code",""),[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)])
    if failed: sys.exit(1)
