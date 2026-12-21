"""Offline startup timing. Only the stdin anchor runs, without API or DB."""
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import time

d = Path('tests/v054/st05')
if __name__=='__main__':
    preview = runpy.run_path(str(d/'preview.py'))
    tree = runpy.run_path(str(d/'completion/tree.py'))
    with tempfile.TemporaryDirectory(dir='/private/tmp') as tmp:
        base = Path(tmp)
        preview['validate'](base/'runtime')
        wrapper = tree['prepare'](base,base/'runtime',preview['SITE'],preview['DEPS'],
                                  time.monotonic()+120,(d/'completion/tree.py').read_bytes())
        elapsed = []
        for _ in range(2):
            start = time.monotonic()
            subprocess.run([wrapper,*tree['ANCHOR']],env={},stdin=subprocess.DEVNULL,timeout=12,check=True)
            elapsed.append(round(time.monotonic()-start,3))
        tree['drain'](base)
    print(json.dumps(dict(deps=preview['DEPS'],anchor_seconds=elapsed,status='PASS')))
