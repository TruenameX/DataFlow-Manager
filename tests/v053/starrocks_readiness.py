"""Read-only native SQL/TLS and co-located HTTPS ingress readiness.

Does not create/start a server, mutate user data or claim ETL acceptance.
"""
import json,ssl,socket,sys
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,HTTPSHandler
from urllib.error import URLError
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(Path(__file__).parent))
from starrocks_stand import load,owned,connect


def main():
    state,_=load();info=owned(state)
    if not info['State']['Running'] or state['port'] in (None,5432):raise RuntimeError('OWN_STARROCKS_NOT_RUNNING')
    result={'status':'NOT VERIFIED','synthetic_only':True,'protected_resources_touched':False,'run_id':state['run_id'],'checks':{}}
    with connect(state) as connection:
        tls=connection._sock.version()
        if tls not in {'TLSv1.2','TLSv1.3'}:raise RuntimeError('SQL_TLS_NOT_STRICT')
        with connection.cursor() as c:
            c.execute('SELECT current_version(),1');version,one=c.fetchone()
        assert one==1 and str(version).startswith('4.0.18')
    result.update(server_version=str(version),sql_tls=tls)
    result['checks']['native_sql_tls_restricted_user']='PASS'
    import certifi
    from dataflow_manager.connectors.mysql import mapped_error
    try:
        with connect({**state,'ca_file':certifi.where()}):pass
    except Exception as error:
        if mapped_error(error).code!='tls_error':raise
        result['checks']['sql_untrusted_fixture_certificate_rejected']='PASS'
    else:raise RuntimeError('UNTRUSTED_SQL_CERTIFICATE_ACCEPTED')
    from types import SimpleNamespace
    from pydantic import SecretStr
    from dataflow_manager.connectors.mysql import MySQLConnector
    auth=json.loads((Path(state['private_dir'])/'auth.json').read_text())
    holder=MySQLConnector.__new__(MySQLConnector)
    holder.config=SimpleNamespace(host='mismatched.example.test',port=state['port'],database='synthetic')
    holder.auth=SimpleNamespace(username=SecretStr(auth['username']),password=SecretStr(auth['password']))
    holder.destination=SimpleNamespace(hostaddr='127.0.0.1',port=state['port'])
    holder._tls=ssl.create_default_context(cafile=state['ca_file']);holder._tls.minimum_version=ssl.TLSVersion.TLSv1_2
    try:connection=holder._connect()
    except Exception as error:
        if mapped_error(error).code!='tls_error':raise
        result['checks']['sql_hostname_mismatch_rejected']='PASS'
    else:connection.close();raise RuntimeError('SQL_WRONG_HOST_ACCEPTED')

    context=ssl.create_default_context(cafile=state['ca_file']);context.minimum_version=ssl.TLSVersion.TLSv1_2
    url='https://127.0.0.1:'+str(state['load_port'])+'/api/health'
    opener=build_opener(ProxyHandler({}),HTTPSHandler(context=context))
    with opener.open(url,timeout=10) as response:
        assert response.status==200
        raw=response.read(65537);assert len(raw)<=65536 and isinstance(json.loads(raw),dict)
    result['checks']['native_be_health_through_fixed_https_ingress']='PASS'
    wrong=ssl.create_default_context();wrong.minimum_version=ssl.TLSVersion.TLSv1_2
    bad=build_opener(ProxyHandler({}),HTTPSHandler(context=wrong))
    try:
        with bad.open(url,timeout=5):pass
    except URLError as error:
        if not isinstance(error.reason,ssl.SSLCertVerificationError):raise
        result['checks']['https_untrusted_fixture_certificate_rejected']='PASS'
    except ssl.SSLCertVerificationError:result['checks']['https_untrusted_fixture_certificate_rejected']='PASS'
    else:raise RuntimeError('UNTRUSTED_HTTPS_CERTIFICATE_ACCEPTED')
    # Exact certificate identity check on the real ingress. No HTTP request and
    # no authentication packet is sent to the mismatched TLS peer.
    raw=socket.create_connection(('127.0.0.1',state['load_port']),timeout=5)
    try:
        try:wrapped=context.wrap_socket(raw,server_hostname='mismatched.example.test')
        except ssl.SSLCertVerificationError:result['checks']['https_hostname_mismatch_rejected']='PASS'
        else:wrapped.close();raise RuntimeError('HTTPS_WRONG_HOST_ACCEPTED')
    finally:raw.close()
    result['status']='PASS';result['scope']='Read-only native SQL/TLS/HTTPS ingress readiness only; not connector ETL, bulk or publication acceptance'
    (ROOT/'tests/v053/starrocks-readiness-results.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS StarRocks native SQL TLS / bounded HTTPS ingress readiness '+str(version))
if __name__=='__main__':
    try:main()
    except Exception:
        import traceback
        folder=ROOT/'tests/v053/.private';folder.mkdir(exist_ok=True,mode=0o700)
        (folder/'starrocks-readiness-error.txt').write_text(traceback.format_exc())
        print('STARROCKS_READINESS_FAILED; private diagnostics retained');raise SystemExit(1)
