"""Verify each relational extra in its own hash-locked non-editable install.

--prepare-only installs dependency groups without claiming wheel validation.
Run without that flag after the primary agent has finalized the wheel build.
No database, Docker, credentials, network policy or system settings are touched.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tomllib

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'tests/v053/optional-install-results.json'
GROUPS={
    'greenplum':set(),
    'teradata':{'teradatasql','Crypto'},
    'vertica':{'vertica_python'},
    'starrocks':{'pymysql'},
    'analytical':{'teradatasql','Crypto','vertica_python','pymysql'},
}
MODULES=('oracledb','certifi','pytds','OpenSSL','pymysql','clickhouse_connect','boto3','pyarrow','teradatasql','Crypto','vertica_python')
DRIVERS={'postgresql':{'psycopg'},'oracle':{'oracledb','certifi'},'mssql':{'pytds','OpenSSL'},
    'mysql':{'pymysql'},'mariadb':{'pymysql'},'clickhouse':{'clickhouse_connect'},'s3':{'boto3','pyarrow'},
    'greenplum':{'psycopg'},'teradata':{'teradatasql'},'vertica':{'vertica_python'},'starrocks':{'pymysql'}}



def run(*args,**kwargs):
    return subprocess.run(args,cwd=ROOT,check=True,**kwargs)


def inspect(python,expected,*,wheel=False,version=None):
    code='''import importlib,importlib.util,importlib.metadata as metadata,json,pathlib,sys
expected=set(json.loads(sys.argv[1]));modules=json.loads(sys.argv[2])
actual={name:importlib.util.find_spec(name) is not None for name in modules}
assert {name for name,exists in actual.items() if exists}==expected,(expected,actual)
for name in expected:importlib.import_module(name)
result={'modules':actual,'driver_imports':'PASS'}
if sys.argv[3]=='wheel':
 import dataflow_manager
 from dataflow_manager.main import app
 from dataflow_manager.connectors.registry import registry
 assert pathlib.Path(dataflow_manager.__file__).is_relative_to(pathlib.Path(sys.prefix))
 assert app.version==sys.argv[4]
 installed=expected|{'psycopg'};drivers=json.loads(sys.argv[5])
 available={ident:registry.get(ident).driver_available for ident in drivers}
 assert available=={ident:set(names)<=installed for ident,names in drivers.items()}
 result.update(application_import='PASS',registry_driver_status=available,editable_source_used=False)
print(json.dumps(result))
'''
    result=run(str(python),'-I','-c',code,json.dumps(sorted(expected)),json.dumps(MODULES),
        'wheel' if wheel else 'deps',version or '',json.dumps({k:sorted(v) for k,v in DRIVERS.items()}),capture_output=True,text=True)
    return json.loads(result.stdout)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare-only',action='store_true');args=parser.parse_args()
    version=tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version']
    wheel=ROOT/f'dist/dataflow_manager-{version}-py3-none-any.whl'
    lock_hash=sha256((ROOT/'uv.lock').read_bytes()).hexdigest()
    if not args.prepare_only:assert wheel.is_file(),'Build/verify the final wheel first'
    report={'status':'DEPENDENCIES_PREPARING' if args.prepare_only else 'IN_PROGRESS',
        'project_version':version,'lock_sha256':lock_hash,'wheel_install_verified':False,
        'groups':{},'system_settings_changed':False,'external_database_accessed':False}
    OUT.write_text(json.dumps(report,indent=2)+'\n')
    for extra,expected in GROUPS.items():
        env=ROOT/'.release_install_verify'/('v053-'+extra);python=env/'bin/python'
        requirements=ROOT/'.release_install_verify'/('v053-'+extra+'-runtime.txt')
        if not python.is_file():run('uv','--cache-dir','.uv-cache','venv',str(env),'--python','3.12')
        run('uv','--cache-dir','.uv-cache','export','--extra',extra,'--frozen','--no-dev','--no-emit-project',
            '--format','requirements.txt','--output-file',str(requirements),stdout=subprocess.DEVNULL)
        # sync ensures repeated verification cannot retain unrelated drivers
        # from a previous test or a project editable installation.
        run('uv','--cache-dir','.uv-cache','pip','sync','--python',str(python),'--require-hashes',str(requirements))
        result=inspect(python,expected)
        result.update(status='DEPENDENCIES_PREPARED',locked_hashes_required=True,
            requirements_sha256=sha256(requirements.read_bytes()).hexdigest(),
            isolated_venv=str(env.relative_to(ROOT)))
        if not args.prepare_only:
            run('uv','--cache-dir','.uv-cache','pip','install','--python',str(python),'--no-deps','--reinstall',str(wheel))
            result.update(inspect(python,expected,wheel=True,version=version));result['status']='PASS'
        report['groups'][extra]=result;OUT.write_text(json.dumps(report,indent=2)+'\n')
    assert sha256((ROOT/'uv.lock').read_bytes()).hexdigest()==lock_hash,'LOCK_CHANGED_DURING_GROUP_INSTALLS'
    if args.prepare_only:report['status']='DEPENDENCIES_PREPARED'
    else:
        report.update(status='PASS',wheel_install_verified=True,wheel_sha256=sha256(wheel.read_bytes()).hexdigest(),
            shared_native_transport_drivers_intentional=True)
    OUT.write_text(json.dumps(report,indent=2)+'\n')
    print('PASS five isolated analytical dependency groups'+(' prepared; wheel verification still pending' if args.prepare_only else ' / final installed wheel / registry driver availability'))


if __name__=='__main__':main()
