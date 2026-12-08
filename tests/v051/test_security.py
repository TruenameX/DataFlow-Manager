"""Actual TLS transport plus pure contextual security checks."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from ipaddress import ip_network
import importlib.util
from pathlib import Path
import socket
import ssl
import threading
import pytest
from dataflow_manager.connectors.network import pinned_pool,pinned_destination
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget,PinnedDestination,resolve_destination,NetworkPolicyDenied


def test_real_tls_identity_redirect_and_ambient_proxy(tmp_path,monkeypatch):
    pytest.importorskip('urllib3')
    spec=importlib.util.spec_from_file_location('v051_tls',Path(__file__).parents[1]/'v05/tls.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    ca,cert,key=module.write_tls(tmp_path/'tls');requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            requests.append(self.path)
            self.send_response(302 if self.path=='/redirect' else 200)
            self.send_header('Content-Length','0')
            if self.path=='/redirect':self.send_header('Location','http://169.254.169.254/latest/meta-data/')
            self.end_headers()
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key)
    server.socket=context.wrap_socket(server.socket,server_side=True)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();port=server.server_port
    monkeypatch.setenv('HTTPS_PROXY','http://169.254.169.254:8080')
    pool=pinned_pool(PinnedDestination('127.0.0.1','127.0.0.1',port),str(ca))
    try:
        assert pool.request('GET',f'https://127.0.0.1:{port}/').status==200
        with pytest.raises(ConnectorError):pool.request('GET',f'https://127.0.0.1:{port}/redirect')
        with pytest.raises(ConnectorError):pool.request('GET','https://169.254.169.254/latest/meta-data/')
        assert requests==['/','/redirect']
        wrong=pinned_pool(PinnedDestination('wrong-name.test','127.0.0.1',port),str(ca))
        try:
            with pytest.raises(Exception):wrong.request('GET',f'https://wrong-name.test:{port}/')
            assert requests==['/','/redirect']
        finally:wrong.clear()
    finally:pool.clear();server.shutdown();server.server_close();thread.join()


def test_mixed_dns_mapped_addresses_and_nonloopback_fail_closed():
    policy=NetworkPolicy((NetworkTarget('source.test',frozenset({443}),(ip_network('127.0.0.1/32'),)),))
    def resolver(*_,**__):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443)),(socket.AF_INET6,socket.SOCK_STREAM,6,'',('::ffff:169.254.169.254',443,0,0))]
    with pytest.raises(NetworkPolicyDenied):resolve_destination(policy,'source.test',443,resolver=resolver)
    external=NetworkPolicy((NetworkTarget('169.254.169.254',frozenset({443}),(ip_network('169.254.169.254/32'),)),))
    with pytest.raises(ConnectorError):pinned_destination(external,'169.254.169.254',443)


def test_native_arrow_schema_and_temporal_narrowing(tmp_path):
    pa=pytest.importorskip('pyarrow')
    from dataflow_manager.connectors.metadata import arrow_columns,file_schema
    from dataflow_manager.connectors.formats import read_batches
    from dataflow_manager.connectors.datasets import conversion,Conversion
    from dataflow_manager.connectors.type_mapping import clickhouse_type
    schema=pa.schema([('tiny',pa.int8()),('time',pa.timestamp('ms',tz='Europe/Moscow'))])
    assert file_schema(arrow_columns(schema)).equals(schema)
    assert conversion(clickhouse_type("DateTime64(3, 'UTC')"),clickhouse_type("DateTime64(1, 'UTC')")) is Conversion.LOSSY
    path=tmp_path/'null.jsonl';path.write_text('{"id":null}\n')
    with pytest.raises(ConnectorError):list(read_batches(path,'jsonl',pa.schema([pa.field('id',pa.int64(),nullable=False)])))
    path.write_text('{"time":"2026-01-01T00:00:00.123456789Z"}\n')
    with pytest.raises(ConnectorError):list(read_batches(path,'jsonl',pa.schema([('time',pa.timestamp('ns',tz='UTC'))])))
