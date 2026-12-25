"""Install wheel offline in an isolated target and verify actual import ownership."""
from pathlib import Path
import tempfile,subprocess,sys,platform,hashlib,shutil,json
here=Path(__file__).resolve().parent
wheel=Path('dist/dataflow_manager-0.5.7.dev0-py3-none-any.whl').resolve()
env=dict(PATH='/usr/bin:/bin',UV_CACHE_DIR=str(Path('.uv-cache').resolve()),UV_OFFLINE='1')
assert platform.system()=='Darwin' and platform.machine()=='x86_64'
with tempfile.TemporaryDirectory(dir=here) as work:
    uv=shutil.which('uv')
    args=[uv,'--no-config','pip','install','--python',sys.executable,'--target',work,'--no-index',str(wheel)]
    clean=subprocess.run(args,env=env,capture_output=True).returncode==0
    if not clean:
        subprocess.run(args+['--no-deps'],env=env,check=True)
    check="""import sys,pathlib,shutil
sys.path.insert(0,sys.argv[1])
import dataflow_manager.main as m
assert pathlib.Path(m.__file__).is_relative_to(sys.argv[1])
assert not shutil.which('java') and 'pyspark' not in sys.modules and not shutil.which('spark-submit')
from fastapi.testclient import TestClient
client=TestClient(m.app,base_url='http://127.0.0.1:8000')
assert client.get('/api/v1/execution/backends').json()['default']=='local'
"""
    subprocess.run([sys.executable,'-ISB' if clean else '-IB','-c',check,work],env=dict(PATH=''),check=True)
assert not Path(work).exists()
(here/'install.json').write_text(json.dumps(dict(system='macOS Intel',sha256=hashlib.sha256(wheel.read_bytes()).hexdigest(),
    offline=True,clean=clean,java_on_path=False,prepared_dependencies=not clean,import_from_target=True,default='local',cleanup=True),indent=2))
