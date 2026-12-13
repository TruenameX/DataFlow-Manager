"""Verify the PostgreSQL-only distribution does not require optional drivers."""
import json
from pathlib import Path
import subprocess
import tomllib

ROOT=Path(__file__).resolve().parents[2]
def run(*args,**kwargs):return subprocess.run(args,cwd=ROOT,check=True,**kwargs)
def main():
    version=tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version']
    env=ROOT/'.release_install_verify/v053base';requirements=ROOT/'.release_install_verify/v053-base.txt'
    if not (env/'bin/python').is_file():run('uv','--cache-dir','.uv-cache','venv',str(env),'--python','3.12')
    run('uv','--cache-dir','.uv-cache','export','--frozen','--no-dev','--no-emit-project','--format','requirements.txt','--output-file',str(requirements),stdout=subprocess.DEVNULL)
    run('uv','--cache-dir','.uv-cache','pip','install','--python',str(env/'bin/python'),'--require-hashes','-r',str(requirements))
    run('uv','--cache-dir','.uv-cache','pip','install','--python',str(env/'bin/python'),'--no-deps','--reinstall',str(ROOT/f'dist/dataflow_manager-{version}-py3-none-any.whl'))
    code="import importlib.util;from dataflow_manager.main import app;from dataflow_manager.connectors.registry import BUILTINS;assert all(importlib.util.find_spec(m) is None for m in ['boto3','pyarrow','clickhouse_connect','oracledb','pytds','pymysql','OpenSSL','teradatasql','vertica_python']);assert app.version=='0.5.3.dev0';print('PASS base PostgreSQL wheel without optional drivers')"
    run(str(env/'bin/python'),'-c',code)
    (ROOT/'tests/v053/base-install-results.json').write_text(json.dumps({'status':'PASS','locked_runtime':True,'optional_drivers_absent':True,'application_imports':True,'editable_source_used':False},indent=2)+'\n')
if __name__=='__main__':main()
