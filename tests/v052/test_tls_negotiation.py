"""A real loopback wire peer must never downgrade authentication to plaintext."""
from ipaddress import ip_network
import importlib.util
from pathlib import Path
import socket,struct,threading
import pytest
from dataflow_manager.connectors.configuration import MySQLConfig,PasswordAuth
from dataflow_manager.connectors.mysql import MySQLConnector
from dataflow_manager.connectors.sdk import ConnectorError
from dataflow_manager.security.network_policy import NetworkPolicy,NetworkTarget


def test_mysql_server_without_tls_receives_no_authentication_packet(tmp_path):
    pytest.importorskip('pymysql')
    from pymysql.constants import CLIENT
    spec=importlib.util.spec_from_file_location('fixture_tls',Path(__file__).parents[1]/'v05/tls.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    ca,_,_=module.write_tls(tmp_path/'tls')
    server=socket.socket();server.bind(('127.0.0.1',0));server.listen(1);port=server.getsockname()[1];received=[]
    flags=CLIENT.PROTOCOL_41|CLIENT.SECURE_CONNECTION|CLIENT.PLUGIN_AUTH|CLIENT.LONG_PASSWORD
    packet=(b'\x0a8.4.13\0'+struct.pack('<I',1234)+b'abcdefgh\0'+struct.pack('<H',flags&65535)+b'\x2d'+struct.pack('<H',2)+struct.pack('<H',flags>>16)+b'\x15'+b'\0'*10+b'ijklmnopqrst\0'+b'mysql_native_password\0')
    def peer():
        conn,_=server.accept()
        try:
            conn.settimeout(4);conn.sendall(len(packet).to_bytes(3,'little')+b'\0'+packet)
            received.append(conn.recv(4096))
        finally:conn.close()
    thread=threading.Thread(target=peer,daemon=True);thread.start()
    policy=NetworkPolicy((NetworkTarget('127.0.0.1',frozenset({port}),(ip_network('127.0.0.1/32'),)),))
    try:
        with pytest.raises(ConnectorError,match='tls_error'):
            MySQLConnector(MySQLConfig(host='127.0.0.1',port=port,database='synthetic'),PasswordAuth(username='fixture_user',password='fixture_password'),policy=policy,ca_file=str(ca))
        thread.join(5);assert not thread.is_alive()
        assert received==[b'']
    finally:server.close()
