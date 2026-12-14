"""Install the actual wheel into clean, independent Python environments."""
from pathlib import Path
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'tests/v054'
wheel=ROOT/'dist/dataflow_manager-0.5.4.dev0-py3-none-any.whl'
env=dict(os.environ,UV_CACHE_DIR=str(ROOT/'.uv-cache'),UV_OFFLINE='1')
profiles={'base':[], 'local-fs':['local_fs'], 'sftp':['local_fs','sftp'],
          'hdfs':['local_fs','hdfs'], 'file-formats':['local_fs'], 'storage':['local_fs','hdfs','sftp','s3']}
probe="""
from importlib.util import find_spec
from dataflow_manager.main import app
from dataflow_manager.connectors.registry import registry
import json
assert app.version=='0.5.4.dev0' and registry.get('teradata').status=='not_verified'
items=[item.public() for item in registry.list()]
print(json.dumps(dict(drivers=sorted(i['connector_id'] for i in items if 'available_formats' in i and i['driver_available']),
    formats=registry.get('local_fs').public()['available_formats'],
    paramiko=find_spec('paramiko') is not None,pyarrow=find_spec('pyarrow') is not None)))
"""
report={}
for extra,drivers in profiles.items():
    with TemporaryDirectory(dir=HERE/'.private') as path:
        python=Path(path)/'env/bin/python'
        def run(*args):
            return subprocess.check_output(args,env=env,cwd=ROOT,stderr=subprocess.DEVNULL)
        run('uv','venv','--python',sys.executable,str(python.parents[1]))
        req=Path(path)/'requirements.txt'
        run('uv','export','--frozen','--no-dev','--no-emit-project',*(() if extra=='base' else ('--extra',extra)),'-o',str(req))
        run('uv','pip','install','--python',str(python),'-r',str(req),str(wheel))
        run('uv','pip','check','--python',str(python))
        result=json.loads(run(str(python),'-I','-c',probe))
        assert result['drivers']==sorted(drivers)
        assert result['paramiko']==('sftp' in drivers)
        assert result['pyarrow']==bool(drivers)
        assert len(result['formats'])==(7 if extra in ('storage','file-formats') else 5 if drivers else 0)
        report[extra]=result
        print(extra,'PASS',flush=True)
(HERE/'optional-results.json').write_text(json.dumps(report,indent=2)+'\n')
