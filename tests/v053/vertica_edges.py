"""Native unrelated-CA rejection, ordinary role and effective session limits."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from vertica_stand import load
from vertica_live import client
from dataflow_manager.connectors.sdk import ConnectorError

def main():
 s,_=load();p=Path(s['private_dir'])/'untrusted-ca.pem';key=ec.generate_private_key(ec.SECP256R1());name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Own unrelated synthetic CA')]);now=datetime.now(timezone.utc)
 cert=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=1)).add_extension(x509.BasicConstraints(ca=True,path_length=None),critical=True).sign(key,hashes.SHA256());p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
 try:
  with client(ca=str(p)):raise AssertionError('UNTRUSTED_CA_ACCEPTED')
 except ConnectorError as e:assert e.code=='tls_error'
 with client() as c:
  assert c._query('SELECT is_super_user FROM v_catalog.users WHERE user_name=CURRENT_USER')[0]['is_super_user'] is False
  assert c._query('SHOW RUNTIMECAP')[0]['setting']=='00:02'
  assert c._query('SHOW MEMORYCAP')[0]['setting']=='2097152'
 r=Path(__file__).parent/'vertica-results.json';v=json.loads(r.read_text());v['checks']['actual_untrusted_certificate_authority_rejected']='PASS';v['checks']['ordinary_user_not_superuser_and_native_session_limits']='PASS';r.write_text(json.dumps(v,indent=2)+'\n');print('PASS Vertica unrelated CA rejection / non-superuser / native session limits')
if __name__=='__main__':main()
