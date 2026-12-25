"""Re-run historical synthetic fixtures without changing historical test results."""
import subprocess,json,sys,re
from pathlib import Path
base=Path(__file__).resolve().parents[2]
assert Path.cwd()==base.parent
for v in ('v056','v055'):
    source=base/v
    p=subprocess.Popen(['.venv/bin/python','-ISB',str(source/'live.py')],env={'PATH':'/usr/local/bin:/usr/bin:/bin'},
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    key=None
    for raw in p.stdout:
        match=re.fullmatch(rb'admission ([a-f0-9]{32})\s*',raw)
        if match:
            key=match[1].decode()
            print(v,key,flush=True)
        if b'Error' in raw and len(raw)<140:
            print(re.findall(r'[A-Za-z]+Error',raw.decode(errors='ignore')),flush=True)
    code=p.wait()
    assert key
    journal=(source if v=='v056' else source/'stand')/('operation-'+key)
    allowed='cleanup workspace_removed negative_targets_unchanged drift_after_ready catalog evolution browser current historical repeat middle file_target deletes_denied denied_current independent_hdfs compare explicit_catalog'.split()
    results={name:json.loads((journal/name).read_bytes()) for name in allowed if (journal/name).is_file()}
    (Path(__file__).parent/(v+'.json')).write_text(json.dumps(dict(operation=key,code=code,evidence=results),indent=2))
    print(v,code,list(results),flush=True)
    assert results['cleanup']['remaining']==0 and results['workspace_removed']
