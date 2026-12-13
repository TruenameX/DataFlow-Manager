"""Actual teradatasql Go-library transport negative tests; not a native DB stand.

Only synthetic TLS/HTTP peers are used. A successful security rejection does not
verify Teradata Connection Check, metadata or ETL against a real Teradata server.
"""
from datetime import datetime,timedelta,timezone
from importlib.metadata import version
from ipaddress import ip_address
import json,os,platform,socket,ssl,sys,threading,traceback
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from pydantic import SecretStr
from dataflow_manager.connectors.teradata import _PinnedBroker,driver_parameters

ROOT=Path(__file__).resolve().parents[2]


def certificate(private,name,san):
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)])
    now=datetime.now(timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=2)).not_valid_after(now+timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True,path_length=None),critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address(san))] if san=='127.0.0.1' else [x509.DNSName(san)]),critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False).sign(key,hashes.SHA256()))
    pem=private/(name+'.pem');keyfile=private/(name+'.key');pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    return pem,keyfile


def scenario(private,mode):
    cert,key=certificate(private,mode,'other.invalid' if mode=='hostname' else '127.0.0.1')
    ca=certificate(private,'untrusted','127.0.0.1')[0] if mode=='untrusted_ca' else cert
    target=socket.socket();target.bind(('127.0.0.1',0));target.listen(2);target.settimeout(4)
    port=target.getsockname()[1]
    forbidden=socket.socket();forbidden.bind(('127.0.0.1',0));forbidden.listen(2);forbidden.settimeout(.2)
    forbidden_port=forbidden.getsockname()[1];observed={'tls_established':False,'http_upgrade':False,'forbidden_connections':0}
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.minimum_version=ssl.TLSVersion.TLSv1_2;context.load_cert_chain(cert,key)
    def peer():
        try:
            stream,_=target.accept()
            with stream:
                try:
                    with context.wrap_socket(stream,server_side=True) as tls:
                        observed['tls_established']=True;observed['tls_version']=tls.version();tls.settimeout(3)
                        request=bytearray()
                        while b'\r\n\r\n' not in request:
                            data=tls.recv(1)
                            if not data or len(request)>8192:break
                            request.extend(data)
                        observed['http_upgrade']=b'upgrade: websocket' in bytes(request).lower();observed['application_bytes']=len(request)
                        # Never save the request bytes; only a protocol boolean.
                        if mode=='redirect':tls.sendall(('HTTP/1.1 307 Temporary Redirect\r\nLocation: https://127.0.0.1:'+str(forbidden_port)+'/\r\nContent-Length: 0\r\nConnection: close\r\n\r\n').encode())
                except (ssl.SSLError,OSError):pass
        except socket.timeout:pass
        finally:target.close()
    thread=threading.Thread(target=peer,daemon=True);thread.start()
    broker=_PinnedBroker(SimpleNamespace(host='127.0.0.1',hostaddr='127.0.0.1',port=port))
    config=SimpleNamespace(host='127.0.0.1',port=port,database='synthetic')
    auth=SimpleNamespace(username=SecretStr('synthetic_wire'),password=SecretStr(uuid4().hex))
    try:
        import teradatasql
        try:
            conn=teradatasql.connect(**driver_parameters(config,auth,ca,broker));conn.close();raise AssertionError('FAKE_PEER_ESTABLISHED_DB_SESSION')
        except teradatasql.Error as error:
            # Native raw diagnostic only in owner-only private file.
            (private/(mode+'-native-error.txt')).write_text(str(error))
            observed['native_connection_rejected']=True
        thread.join(5)
        try:
            remote,_=forbidden.accept();remote.close();observed['forbidden_connections']+=1
        except socket.timeout:pass
        observed['pinned_broker_tunnels']=broker.accepted;observed['broker_denied_endpoints']=broker.denied
        assert broker.accepted>=1,'DRIVER_BYPASSED_MANDATORY_PROXY'
        assert observed['forbidden_connections']==0,'DRIVER_FOLLOWED_UNAPPROVED_ENDPOINT'
        if mode!='redirect':assert observed.get('application_bytes',0)==0,'APPLICATION_BYTES_BEFORE_TLS_CERT_VERIFICATION'
        else:assert observed['tls_established'] and observed.get('application_bytes',0)>0,'NATIVE_TLS_APPLICATION_PROTOCOL_NOT_OBSERVED'
    finally:broker.close();thread.join(1);forbidden.close()
    observed['status']='PASS';return observed


def main():
    os.umask(0o077);private=ROOT/'tests/v053/.private'/('teradata_transport_'+uuid4().hex);private.mkdir(parents=True,mode=0o700)
    try:
        results={mode:scenario(private,mode) for mode in ('untrusted_ca','hostname','redirect')}
        evidence={'status':'PASS','scope':'Real native-driver HTTPS/proxy security rejections against synthetic TLS/HTTP peers; NOT a Teradata DB integration test',
            'server_profile':'NOT VERIFIED','driver':'teradatasql '+version('teradatasql'),'client_architecture':platform.machine(),'os_version':platform.mac_ver()[0],
            'results':results,'synthetic_only':True,'user_records_saved':False,'protected_resources_touched':False}
        (ROOT/'tests/v053/teradata-transport-results.json').write_text(json.dumps(evidence,indent=2)+'\n')
        print('PASS native Teradata driver TLS/hostname/proxy/redirect negative checks; DB profile NOT VERIFIED')
    except BaseException:
        (private/'failure.txt').write_text(traceback.format_exc());print('TERADATA_TRANSPORT_FAILED: private diagnostics retained');raise SystemExit(1)
if __name__=='__main__':main()
