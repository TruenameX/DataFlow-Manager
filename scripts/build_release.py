"""Package the built console into the Python distribution; no network or secrets."""
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
frontend = ROOT / 'frontend'
subprocess.run(['npm', 'run', 'build'], cwd=frontend, check=True)
source = frontend / 'dist'
target = ROOT / 'src/dataflow_manager/static'
if not (source / 'index.html').is_file():
    sys.exit('Frontend build is missing')
# Only this generated package directory is replaced, never user data.
if target.exists():
    shutil.rmtree(target)
shutil.copytree(source, target)
print('Console assets packaged into src/dataflow_manager/static')
