"""Bootstrap only the attested new Vertica fixture; secrets use stdin/files."""
import json,sys
from pathlib import Path
from uuid import uuid4
from vertica_stand import load,docker,save,sql,attest

def main():
 s,path=load();attest(s);private=Path(s['private_dir'])
 body=r'''set -eu
if ! getent passwd dbadmin >/dev/null; then
 groupadd -g 995 verticadba
 useradd -u 997 -g 995 -m -d /home/dbadmin -s /bin/bash dbadmin
fi
mkdir -p /data /opt/vertica/log /vertica/tmp
chown -R 997:995 /data /opt/vertica/log /opt/vertica/config /vertica /home/dbadmin
su dbadmin -c 'cd /opt/vertica/config/https_certs && /opt/vertica/bin/gen_httpstls_json.sh' >/opt/vertica/log/dfm_cert_setup.log 2>&1
cd /opt/vertica/config/https_certs
cp rootca_cert.pem rootca.pem
cp nma_cert.pem vertica_https.pem
cp nma_key.pem vertica_https.key
cp dbadmin_cert.pem dbadmin.pem
cp dbadmin_key.pem dbadmin.key
chown 997:995 rootca.pem vertica_https.pem vertica_https.key dbadmin.pem dbadmin.key
su dbadmin -c 'nohup /opt/vertica/bin/node_management_agent >/opt/vertica/log/nma.log 2>&1 </dev/null &'
'''
 docker('exec','-i','--user','0',s['container_id'],'bash',input=body.encode())
 info=attest(s);network=info['NetworkSettings']['Networks'][s['network']];address=network['IPAddress']
 # Initial empty password is native default only inside this newly owned
 # bootstrap. Auth/TLS are configured before application credentials are used.
 docker('exec','--user','dbadmin',s['container_id'],'/opt/vertica/bin/vcluster','create_db','--db-name',s['database'],'--hosts',address,
  '--catalog-path','/data','--data-path','/data','--password-file','/dev/null','--skip-package-install','--config-param','HttpServerConf=/opt/vertica/config/https_certs/httpstls.json',timeout=300)
 (private/'bootstrap.log').write_text('CREATE_DB_ACKNOWLEDGED\n')
 version=sql(s,'SELECT version();');license=sql(s,'SELECT display_license();')
 if 'Community Edition' not in license or 'Perpetual' not in license:raise RuntimeError('VERTICA_LICENSE_NOT_CONFIRMED')
 s['server_version']=version.removeprefix('Vertica Analytic Database v').strip();s['license_profile']='Community Edition / Perpetual / 1TB /3nodes';save(s,path)
 print('OWNED_VERTICA_NATIVE_READY '+s['server_version']+' CE_PERPETUAL')
if __name__=='__main__':main()
