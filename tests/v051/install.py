"""Install the built wheel and its locked runtime into a dedicated local venv."""
import json
from pathlib import Path
import subprocess
import tomllib

ROOT=Path(__file__).resolve().parents[2]
def run(*args):subprocess.run(args,cwd=ROOT,check=True)
def main():
    version=tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version']
    wheel=ROOT/f'dist/dataflow_manager-{version}-py3-none-any.whl'
    assert wheel.is_file(),'Build/verify the wheel first'
    env=ROOT/'.release_install_verify/v051env';requirements=ROOT/'.release_install_verify/v051-runtime.txt'
    if not (env/'bin/python').is_file():run('uv','--cache-dir','.uv-cache','venv',str(env),'--python','3.12')
    subprocess.run(['uv','--cache-dir','.uv-cache','export','--all-extras','--frozen','--no-dev','--no-emit-project','--format','requirements.txt','--output-file',str(requirements)],cwd=ROOT,stdout=subprocess.DEVNULL,check=True)
    run('uv','--cache-dir','.uv-cache','pip','install','--python',str(env/'bin/python'),'--require-hashes','-r',str(requirements))
    run('uv','--cache-dir','.uv-cache','pip','install','--python',str(env/'bin/python'),'--no-deps','--reinstall',str(wheel))
    code="import pathlib,sys,dataflow_manager,duckdb;assert pathlib.Path(dataflow_manager.__file__).is_relative_to(pathlib.Path(sys.prefix));assert duckdb.__version__=='2.0.1';print('PASS isolated installed wheel runtime')"
    run(str(env/'bin/python'),'-c',code)
    (ROOT/'tests/v051/install-results.json').write_text(json.dumps({'status':'PASS','wheel_version':version,'locked_runtime_dependencies':True,'isolated_venv':True,'editable_source_used':False},indent=2)+'\n')

if __name__=='__main__':main()
