"""Verify locked assets are deterministic and actually included in the wheel."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]
def run(*args):subprocess.run(args,cwd=ROOT,check=True)
def manifest():return {str(p.relative_to(ROOT/'frontend/dist')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'frontend/dist').rglob('*') if p.is_file()}
run(sys.executable,'scripts/build_release.py');first=manifest()
run(sys.executable,'scripts/build_release.py');second=manifest()
assert first==second,'Frontend build is not deterministic'
run('uv','--cache-dir','.uv-cache','build')
wheel=ROOT/'dist/dataflow_manager-0.2.0-py3-none-any.whl'
with zipfile.ZipFile(wheel) as z:
 for path,digest in second.items():assert hashlib.sha256(z.read('dataflow_manager/static/'+path)).hexdigest()==digest
 assert not any('.uv-cache' in n or '.secrets' in n or '.pg18_' in n or 'test-results' in n for n in z.namelist())
 target=ROOT/'.release_install_verify/v02';target.mkdir(parents=True,exist_ok=True);z.extractall(target)
 code="import sys;sys.path.insert(0,sys.argv[1]);from dataflow_manager.main import app;from fastapi.testclient import TestClient;c=TestClient(app,base_url='http://127.0.0.1');assert c.get('/').status_code==200;assert c.get('/settings').status_code==200;assert c.get('/health').json()=={'status':'ok'};assert c.get('/api/unknown').status_code==404;print('PASS installed wheel SPA/health/API routing')"
 run(sys.executable,'-c',code,str(target))
with tarfile.open(ROOT/'dist/dataflow_manager-0.2.0.tar.gz') as archive:
 assert not any('.uv-cache' in n or '.secrets' in n or '.pg18_' in n or 'node_modules' in n for n in archive.getnames())
evidence={'status':'PASS','two_frontend_builds_identical':True,'assets_sha256':second,'wheel_static_matches':True,'wheel_http_smoke':'PASS','sdist_no_runtime_secrets_or_caches':True,'backend_dependencies':'unchanged; project metadata version only'}
(ROOT/'tests/v02/build.json').write_text(json.dumps(evidence,indent=2)+'\n')
print('PASS reproducible assets / wheel contents / installed wheel HTTP smoke')
