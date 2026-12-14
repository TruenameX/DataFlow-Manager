"""No real credentials or sockets in the default remote-storage suite."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from dataflow_manager.connectors.hdfs import HDFSAuth, HDFSConfig, HDFSStorage
from dataflow_manager.connectors.sftp import SFTPAuth, SFTPConfig, SFTPStorage
from dataflow_manager.connectors.remote_storage import validate
from dataflow_manager.connectors.sdk import ConnectorError


@pytest.mark.parametrize("key", ["", ".", "..", "x//y", "/abs", "dir/../file", "file://abc",
                                 "x\\y", "x%2fy", "c:d", "bad\n", ".git/config", ".dfm-tmp-x",
                                 "a/" * 16 + "a", "?" , "a#b", "x"*256])
def test_unsafe_key(key):
    with pytest.raises(ConnectorError):
        validate(key)


def test_remote_credentials(monkeypatch):
    sentinel = uuid4().hex
    monkeypatch.delenv("DATAFLOW_REMOTE_PROFILES", raising=False)
    for adapter, credentials in [(HDFSStorage,HDFSAuth), (SFTPStorage,SFTPAuth)]:
        auth = credentials(username="user", password=sentinel)
        assert sentinel not in repr(auth)
        config = {"host":"127.0.0.1","port":2222}
        if adapter==SFTPStorage:
            config["host_key"]="SHA256:"+"A"*43
        with pytest.raises(ConnectorError, match="network_policy_denied"):
            adapter(config, auth)
        with pytest.raises(ValidationError) as exc:
            credentials(username="user",password=sentinel,private_key=sentinel)
        assert sentinel not in str(exc.value)
    with pytest.raises(ValidationError):
        HDFSConfig(host="x",port=1,root="/a/../b")
    with pytest.raises(ValidationError):
        SFTPConfig(host="x",port=22,host_key="unknown")


@pytest.mark.parametrize("status",[301,302,303,307,308])
def test_no_webhdfs_redirect(status):
    pytest.importorskip("urllib3")
    h = HDFSStorage.__new__(HDFSStorage)
    h.config=HDFSConfig(host="localhost",port=443)
    h.url="https://localhost/webhdfs/v1"
    h._headers={"Authorization":"Basic "+uuid4().hex}
    calls=[]
    def request(*args,**kwargs):
        assert kwargs["redirect"] is kwargs["retries"] is False
        calls.append(args[1])
        return SimpleNamespace(status=status,headers={"Location":"https://other/"},
                               close=lambda:None,release_conn=lambda:None)
    h.pool=SimpleNamespace(request=request)
    with pytest.raises(ConnectorError):
        h._request("GET","/data","OPEN")
    assert calls==["https://localhost/webhdfs/v1/data?op=OPEN"]


def test_rename_false_or_lost_ack(tmp_path):
    local=tmp_path/"file"
    local.write_bytes(b"x")
    for result in ({"boolean":False},None):
        h=HDFSStorage.__new__(HDFSStorage)
        h._destination=lambda key:"/data/"+key
        h._create=lambda *args:setattr(h,"cleanup_status","pending")
        h._info=lambda key:{"size":1}
        def request(*args,**kwargs):
            if result is None:
                raise OSError()
            return result
        h._request=request
        with pytest.raises(ConnectorError,match="unknown_write_result"):
            h.put("x",local,cancel=lambda:None)
        assert h.cleanup_status=="unknown"


@pytest.mark.parametrize("storage", [HDFSStorage,SFTPStorage])
def test_unconfirmed_create_and_aborted_worker(tmp_path,storage):
    from dataflow_manager.execution.domain import ExecutionError
    h=storage.__new__(storage)
    local=tmp_path/"file"
    local.write_bytes(b"x")
    h._destination=lambda key:"/data/"+key
    def abort():
        raise ExecutionError("cancelled")
    with pytest.raises(ExecutionError,match="cancelled"):
        h.put("x",local,cancel=abort)
    def interrupted(*args):
        h.cleanup_status="unknown"
        raise ConnectionResetError()
    h._create=interrupted
    with pytest.raises(ConnectorError,match="unknown_write_result"):
        h.put("x",local,cancel=lambda:None)
    assert h.cleanup_status=="unknown"
