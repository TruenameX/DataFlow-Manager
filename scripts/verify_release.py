"""Verify locked assets are deterministic and actually included in the wheel."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile
import tomllib
import argparse

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--evidence');args=parser.parse_args()
VERSION=tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version']
PROFILE='v057' if VERSION.startswith('0.5.7') else 'v056' if VERSION.startswith('0.5.6') else 'v055' if VERSION.startswith('0.5.5') else 'v054' if VERSION.startswith('0.5.4') else 'v053' if VERSION.startswith('0.5.3') else 'v052' if VERSION.startswith('0.5.2') else 'v051' if VERSION.startswith('0.5.1') else 'v05' if VERSION.startswith('0.5.') else ('v04' if VERSION.startswith('0.4.') else ('v03' if VERSION.startswith('0.3.') else 'v02'))
EVIDENCE=(ROOT/(args.evidence or f'tests/{PROFILE}/build.json')).resolve();assert EVIDENCE.is_relative_to(ROOT)
def run(*args):subprocess.run(args,cwd=ROOT,check=True)
def manifest():return {str(p.relative_to(ROOT/'frontend/dist')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'frontend/dist').rglob('*') if p.is_file()}
run(sys.executable,'scripts/build_release.py');first=manifest()
run(sys.executable,'scripts/build_release.py');second=manifest()
assert first==second,'Frontend build is not deterministic'
run('uv','--cache-dir','.uv-cache','build')
wheel=ROOT/f'dist/dataflow_manager-{VERSION}-py3-none-any.whl'
python_manifest={str(p.relative_to(ROOT/'src')):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'src/dataflow_manager').rglob('*.py')}
with zipfile.ZipFile(wheel) as z:
 for path,digest in python_manifest.items():assert hashlib.sha256(z.read(path)).hexdigest()==digest
 for path,digest in second.items():assert hashlib.sha256(z.read('dataflow_manager/static/'+path)).hexdigest()==digest
 assert not any('.uv-cache' in n or '.secrets' in n or '.pg18_' in n or '.pg14_' in n or '.execution/' in n or 'test-results' in n for n in z.namelist())
 target=ROOT/'.release_install_verify'/PROFILE;target.mkdir(parents=True,exist_ok=True);z.extractall(target)
 code="import sys;sys.path.insert(0,sys.argv[1]);from dataflow_manager.main import app;from fastapi.testclient import TestClient;c=TestClient(app,base_url='http://127.0.0.1');assert c.get('/').status_code==200;assert c.get('/settings').status_code==200;assert c.get('/metadata').status_code==200;assert c.get('/pipelines').status_code==200;assert c.get('/health').json()=={'status':'ok'};assert c.get('/api/unknown').status_code==404;"+("assert c.get('/execution').status_code==200;assert c.get('/api/v1/execution/capabilities').json()['enabled'] is False;" if PROFILE in ('v05','v051','v052','v053','v054','v055','v056','v057') else '')+"print('PASS installed wheel SPA/health/API routing')"
 run(sys.executable,'-c',code,str(target))
with tarfile.open(ROOT/f'dist/dataflow_manager-{VERSION}.tar.gz') as archive:
 assert not any('.uv-cache' in n or '.secrets' in n or '.pg18_' in n or '.pg14_' in n or '.execution/' in n or 'node_modules' in n for n in archive.getnames())
 if PROFILE in ('v04','v05','v051','v052','v053','v054','v055','v056','v057'):
  for required in ('alembic.ini','migrations/versions/0004_pipelines.py','frontend/package-lock.json','frontend/src/features/pipelines/Designer.tsx','scripts/build_release.py'):
   assert any(n.endswith('/'+required) for n in archive.getnames()),required+' missing from sdist'
 if PROFILE in ('v05','v051','v052','v053','v054','v055','v056','v057'):
  for required in ('migrations/versions/0005_execution.py','frontend/src/features/execution/Workspace.tsx','docs/v0.5/SPECIFICATION.md'):
   assert any(n.endswith('/'+required) for n in archive.getnames()),required+' missing from sdist'
evidence={'status':'PASS','two_frontend_builds_identical':True,'assets_sha256':second,'wheel_static_matches':True,'wheel_python_matches':True,'python_sha256':python_manifest,'wheel_http_smoke':'PASS','sdist_no_runtime_secrets_or_caches':True,'backend_dependencies':(('base unchanged; optional Oracle/SQLServer/MySQL/MariaDB extras added' if PROFILE in ('v052','v053','v054','v055','v056','v057') else 'base unchanged; optional ClickHouse and S3/Arrow extras added') if PROFILE in ('v051','v052','v053','v054','v055','v056','v057') else 'DuckDB2.0.1 added; previous versions unchanged' if PROFILE=='v05' else 'unchanged; project metadata version only')}
if PROFILE in ('v054','v055','v056','v057'):
 evidence['backend_dependencies']='Base unchanged. Optional storage, local-fs, hdfs, sftp and file-formats.'
 with tarfile.open(ROOT/f'dist/dataflow_manager-{VERSION}.tar.gz') as archive:
  for required in ('migrations/versions/0010_storage.py','frontend/src/features/connectors/StorageExplorer.tsx','uv.lock',
                   'docs/v0.5.4/SPECIFICATION.md','docs/v0.5.4/FORMATS.md','docs/v0.5.4/RUNBOOK.md'):
   assert any(n.endswith('/'+required) for n in archive.getnames())
if PROFILE in ('v055','v056','v057'):
 evidence['backend_dependencies']='Unchanged from v0.5.4. No mandatory Hadoop client.'
 with tarfile.open(ROOT/f'dist/dataflow_manager-{VERSION}.tar.gz') as archive:
  for required in ('src/dataflow_manager/connectors/partition_catalog.py','frontend/src/features/connectors/PartitionCatalog.tsx','docs/v0.5.5/SPECIFICATION.md'):
   assert any(n.endswith('/'+required) for n in archive.getnames()),required
if PROFILE in ('v056','v057'):
 evidence['backend_dependencies']='Base unchanged. Optional lakehouse with PyIceberg 0.12.0, PyArrow and fastavro.'
 with tarfile.open(ROOT/f'dist/dataflow_manager-{VERSION}.tar.gz') as archive:
  for required in ('src/dataflow_manager/connectors/iceberg.py','src/dataflow_manager/connectors/iceberg_io.py',
                   'frontend/src/features/connectors/Lakehouse.tsx','docs/v0.5.6/SPECIFICATION.md'):
   assert any(n.endswith('/'+required) for n in archive.getnames()),required
if PROFILE=='v057':
 evidence['backend_dependencies']='Unchanged from v0.5.6. No JVM or Spark in DFM.'
 with tarfile.open(ROOT/f'dist/dataflow_manager-{VERSION}.tar.gz') as archive:
  for required in ('src/dataflow_manager/execution/backends.py','src/dataflow_manager/execution/spark.py',
                   'frontend/src/features/execution/Backends.tsx','docs/v0.5.7/SPECIFICATION.md'):
   assert any(n.endswith('/'+required) for n in archive.getnames()),required
if PROFILE=='v053':
 evidence['backend_dependencies']='Base unchanged. Optional Greenplum, Vertica, StarRocks, Teradata and analytical extras.'
 with tarfile.open(ROOT/f'dist/dataflow_manager-{VERSION}.tar.gz') as archive:
  for required in ('migrations/versions/0009_analytical_connectors.py','docs/v0.5.3/SPECIFICATION.md','uv.lock'):
   assert any(n.endswith('/'+required) for n in archive.getnames())
EVIDENCE.write_text(json.dumps(evidence,indent=2)+'\n')
print('PASS reproducible assets / wheel contents / installed wheel HTTP smoke')
