"""Synthetic limited credentials and native server TLS; secrets never argv."""
import json
from pathlib import Path
from uuid import uuid4
from vertica_stand import load,sql,save,docker

def main():
 s,path=load();private=Path(s['private_dir']);auth={'username':'synthetic','password':uuid4().hex};ro={'username':'readonly','password':uuid4().hex}
 (private/'auth.json').write_text(json.dumps(auth));(private/'readonly-auth.json').write_text(json.dumps(ro))
 sql(s,"""CREATE KEY dfm_ca_key TYPE 'RSA' LENGTH 2048;
CREATE CA CERTIFICATE dfm_ca SUBJECT '/CN=DFM Vertica synthetic CA' VALID FOR 30 KEY dfm_ca_key;
CREATE KEY dfm_server_key TYPE 'RSA' LENGTH 2048;
CREATE CERTIFICATE dfm_server SUBJECT '/CN=vertica.test' SIGNED BY dfm_ca VALID FOR 30 EXTENSIONS 'subjectAltName'='IP:127.0.0.1,DNS:vertica.test','extendedKeyUsage'='serverAuth' KEY dfm_server_key;
ALTER TLS CONFIGURATION server CERTIFICATE dfm_server TLSMODE 'ENABLE';
CREATE SCHEMA etl;
CREATE USER synthetic IDENTIFIED BY '"""+auth['password']+"""';
CREATE USER readonly IDENTIFIED BY '"""+ro['password']+"""';
GRANT USAGE ON SCHEMA etl TO synthetic,readonly;
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA etl TO synthetic;
GRANT SELECT ON ALL TABLES IN SCHEMA etl TO readonly;
CREATE AUTHENTICATION dfm_no_plain METHOD 'reject' HOST NO TLS '0.0.0.0/0';
GRANT AUTHENTICATION dfm_no_plain TO synthetic,readonly;
""")
 pem=sql(s,"SELECT certificate_text FROM v_catalog.certificates WHERE name='dfm_ca';")
 start=pem.index('-----BEGIN CERTIFICATE-----');end=pem.index('-----END CERTIFICATE-----')+len('-----END CERTIFICATE-----')
 ca=private/'ca.pem';ca.write_text(pem[start:end]+'\n');s['ca_file']=str(ca);s['schema']='etl';s['auth_file']=str(private/'auth.json');s['readonly_auth_file']=str(private/'readonly-auth.json');save(s,path)
 print('OWNED_VERTICA_NATIVE_TLS_CONFIGURED')
if __name__=='__main__':main()
